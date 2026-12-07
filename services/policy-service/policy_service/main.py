"""App factory and composition root for policy-service."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable

from fastapi import FastAPI

from insurance_ai.base import default_llm_client
from insurance_ai.guardrails import AIAccessRecorder
from insurance_shared.audit import AccessAuditor
from insurance_shared.db import create_db_engine, create_session_factory
from insurance_shared.fastapi_audit import AccessAuditMiddleware, access_log_router
from insurance_shared.fastapi_errors import install_exception_handlers
from insurance_shared.http_guard import GuardPolicy, RouteRule, SecurityGuardMiddleware
from insurance_shared.logging import configure_logging
from insurance_shared.messaging import OutboxRelay, build_publisher
from insurance_shared.messaging.consumer import RabbitMQConsumer
from insurance_shared.middleware import CorrelationIdMiddleware
from insurance_shared.security import ServiceTokenProvider, TokenService, TokenSettings
from policy_service import SERVICE_NAME, __version__
from policy_service.api import routes
from policy_service.application.assistant import PolicyAssistantService
from policy_service.application.dto import LifecyclePolicy
from policy_service.application.ports import Clock, CustomerKycGateway, PolicyAssistant
from policy_service.application.services import PolicyApplicationService
from policy_service.application.wordings import WordingSearchService
from policy_service.config import PolicySettings
from policy_service.domain.rules import utcnow
from policy_service.infrastructure.assistant import AgentPolicyAssistant
from policy_service.infrastructure.customer_gateway import HttpCustomerKycGateway
from policy_service.infrastructure.orm import AccessAuditRow, Base, OutboxEventRow
from policy_service.infrastructure.repositories import SqlUnitOfWork
from policy_service.infrastructure.wording_sources import (
    AzureBlobWordingSource,
    LocalWordingSource,
    RefreshingWordingIndex,
    WordingSource,
)

logger = logging.getLogger(__name__)

SECURITY_ROUTES: tuple[RouteRule, ...] = (  # SEC-15
    RouteRule("POST", "/api/v1/assistant/chat", bucket="ai"),  # POL-BR-35
)
_DEFAULT = object()
CONSUMED_EVENTS = ["customer.deactivated"]


async def _periodic(name: str, fn: Callable[[], object], interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(fn)
        except Exception:  # keep the loop alive no matter what
            logger.exception("periodic task failed", extra={"task": name})


def build_wording_source(settings: PolicySettings) -> WordingSource:
    """POL-BR-25. Missing Azure configuration fails start-up; an unreachable store does not (POL-BR-26)."""
    if settings.wording_source == "azure_blob":
        return AzureBlobWordingSource.connect(
            container_name=settings.wording_blob_container,
            prefix=settings.wording_blob_prefix,
            connection_string=settings.azure_storage_connection_string,
            account_url=settings.azure_storage_account_url,
        )
    return LocalWordingSource()


def build_policy_assistant(settings: PolicySettings, recorder: AIAccessRecorder | None) -> PolicyAssistant | None:
    """POL-BR-32/35: None when the assistant is disabled; the LLM client only when its backend asks for one."""
    if not settings.assistant_enabled:
        return None
    backend = settings.effective_assistant_backend
    llm = default_llm_client() if backend in {"llm", "claude"} else None  # AI-PROV-01, wrapped in AI-GUARD-01
    return AgentPolicyAssistant(backend, llm=llm, recorder=recorder)


def create_app(
    settings: PolicySettings | None = None,
    clock: Clock = utcnow,
    wording_source: WordingSource | None = None,  # injected in tests (e.g. a fake blob container)
    customer_gateway: CustomerKycGateway | None = None,  # injected in tests / cross-service harness
    policy_assistant: PolicyAssistant | object | None = _DEFAULT,  # injected in tests; None = disabled
) -> FastAPI:
    settings = settings or PolicySettings.from_env()
    configure_logging(settings.service_name, settings.log_level, settings.env)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    publisher = build_publisher(settings.messaging_backend, settings.rabbitmq_url, settings.events_exchange)
    relay = OutboxRelay(session_factory, OutboxEventRow, publisher)
    token_service = TokenService(
        TokenSettings(
            secret=settings.jwt_secret,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            expires_minutes=settings.jwt_expires_minutes,
        )
    )
    if customer_gateway is None:
        customer_gateway = HttpCustomerKycGateway(
            settings.customer_service_url,
            ServiceTokenProvider(token_service, SERVICE_NAME),
            timeout_seconds=settings.customer_service_timeout_seconds,
        )
    service = PolicyApplicationService(
        uow_factory=lambda: SqlUnitOfWork(session_factory, after_commit=relay.flush),
        clock=clock,
        lifecycle=LifecyclePolicy(
            quote_validity_days=settings.quote_validity_days,
            max_start_delay_days=settings.max_start_delay_days,
            renewal_window_days=settings.renewal_window_days,
            renewal_grace_days=settings.renewal_grace_days,
        ),
        kyc=customer_gateway,
    )
    wording_index = RefreshingWordingIndex(wording_source or build_wording_source(settings))
    if settings.wording_source == "local" and wording_source is None:
        wording_index.load_or_raise()  # POL-BR-21: a bad packaged wording file fails start-up
    wording_service = WordingSearchService(wording_index)
    access_auditor = AccessAuditor(session_factory, AccessAuditRow, clock)  # SEC-12, POL-BR-28
    if policy_assistant is _DEFAULT:
        policy_assistant = build_policy_assistant(settings, access_auditor)
    assistant_service = PolicyAssistantService(
        wording_index,
        policy_assistant,  # type: ignore[arg-type]
        service,
        top_k=settings.assistant_top_k,
    )
    consumer = None
    if settings.messaging_backend == "rabbitmq":
        consumer = RabbitMQConsumer(
            settings.rabbitmq_url,
            settings.events_exchange,
            settings.consumer_queue,
            CONSUMED_EVENTS,
            service.handle_customer_deactivated,
            max_attempts=settings.consumer_max_attempts,
        )

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        Base.metadata.create_all(engine)
        service.expire_due_policies()
        relay.flush()
        tasks = []
        if settings.messaging_backend == "rabbitmq":
            tasks.append(asyncio.create_task(_periodic("outbox", relay.flush, settings.outbox_relay_interval_seconds)))
        if settings.expiry_sweep_interval_seconds > 0:
            tasks.append(
                asyncio.create_task(
                    _periodic("expiry-sweep", service.expire_due_policies, settings.expiry_sweep_interval_seconds)
                )
            )
        if not wording_index.versions:  # remote source (or injected): first load, never fatal (POL-BR-26)
            await asyncio.to_thread(wording_index.refresh)
        if settings.wording_source == "azure_blob" and settings.wording_refresh_seconds > 0:
            tasks.append(
                asyncio.create_task(
                    _periodic("wording-refresh", wording_index.refresh, settings.wording_refresh_seconds)
                )
            )
        if consumer:
            consumer.start()
        logger.info(
            "service started",
            extra={
                "version": __version__,
                "wording_source": wording_index.source_name,
                "wordings": wording_index.versions,
                "assistant": policy_assistant is not None,
                "assistant_backend": getattr(policy_assistant, "backend", None),
                "assistant_model": getattr(policy_assistant, "model", None),
            },
        )
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            if consumer:
                consumer.stop()
            publisher.close()
            engine.dispose()
            logger.info("service stopped")

    app = FastAPI(
        title="policy-service",
        version=__version__,
        description="Quotes, policy purchase, renewal, cancellation and expiry. Spec: services/policy-service/specs.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.publisher = publisher
    app.state.outbox_relay = relay
    app.state.token_service = token_service
    app.state.policy_service = service
    app.state.wording_service = wording_service
    app.state.assistant_service = assistant_service
    app.state.access_auditor = access_auditor

    app.add_middleware(SecurityGuardMiddleware, policy=GuardPolicy.from_settings(settings, SECURITY_ROUTES))
    app.add_middleware(AccessAuditMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    install_exception_handlers(app)
    for router in (
        routes.quotes,
        routes.policies,
        routes.assistant,
        routes.internal,
        routes.health,
        access_log_router(),
    ):
        app.include_router(router)
    return app


def run() -> None:  # pragma: no cover - entry point
    import uvicorn

    uvicorn.run("policy_service.main:create_app", factory=True, host="0.0.0.0", port=8002)  # noqa: S104  # nosec B104 - container entrypoint


if __name__ == "__main__":  # pragma: no cover
    run()

__all__ = ["SERVICE_NAME", "create_app"]
