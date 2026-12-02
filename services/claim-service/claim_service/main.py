"""App factory and composition root for claim-service."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI

from claim_service import SERVICE_NAME, __version__
from claim_service.api import routes
from claim_service.application.ports import ClaimClassifier, Clock, CoverageChecker, PolicyGateway
from claim_service.application.services import ClaimApplicationService
from claim_service.config import ClaimSettings
from claim_service.infrastructure.classifier import AgentClaimClassifier
from claim_service.infrastructure.coverage import HttpWordingRetriever, RagCoverageChecker
from claim_service.infrastructure.orm import Base, OutboxEventRow
from claim_service.infrastructure.policy_gateway import HttpPolicyGateway
from claim_service.infrastructure.repositories import SqlUnitOfWork
from insurance_ai.base import AzureOpenAIJSONClient, ClaudeJSONClient
from insurance_ai.coverage_check import CoverageCheckAgent
from insurance_shared.clock import utcnow
from insurance_shared.db import create_db_engine, create_session_factory
from insurance_shared.fastapi_errors import install_exception_handlers
from insurance_shared.logging import configure_logging
from insurance_shared.messaging import OutboxRelay, build_publisher
from insurance_shared.messaging.consumer import RabbitMQConsumer
from insurance_shared.middleware import CorrelationIdMiddleware
from insurance_shared.security import ServiceTokenProvider, TokenService, TokenSettings

logger = logging.getLogger(__name__)
_DEFAULT = object()


async def _relay_loop(relay: OutboxRelay, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(relay.flush)
        except Exception:  # keep the loop alive no matter what
            logger.exception("outbox relay iteration failed")


def build_coverage_agent(
    settings: ClaimSettings, llm: ClaudeJSONClient | AzureOpenAIJSONClient | None = None
) -> CoverageCheckAgent | None:
    """CLM-BR-26: the coverage check picks its own backend; None when the check is disabled."""
    backend = settings.effective_coverage_backend
    if not settings.coverage_check_enabled or backend == "off":
        return None
    if backend == "claude" and llm is None and settings.coverage_ai_provider == "azure_openai":
        llm = AzureOpenAIJSONClient(  # CLM-BR-28
            settings.coverage_ai_model or "",
            endpoint=settings.azure_openai_endpoint,
            api_version=settings.openai_api_version,
            timeout_seconds=settings.coverage_llm_timeout_seconds,
            max_retries=1,
        )
    elif backend == "claude" and llm is None:
        llm = ClaudeJSONClient(
            model=settings.coverage_ai_model,
            effort=settings.coverage_ai_effort,
            provider=settings.coverage_ai_provider,  # CLM-BR-27
            timeout_seconds=settings.coverage_llm_timeout_seconds,
            max_retries=1,
            foundry_resource=settings.anthropic_foundry_resource,
            foundry_base_url=settings.anthropic_foundry_base_url,
            fallback_model=settings.coverage_ai_fallback_model,
        )
    return CoverageCheckAgent(backend=backend, llm=llm)


def create_app(
    settings: ClaimSettings | None = None,
    clock: Clock = utcnow,
    policy_gateway: PolicyGateway | None = None,
    classifier: ClaimClassifier | object | None = _DEFAULT,  # _DEFAULT -> build from settings; None -> no AI
    coverage_checker: CoverageChecker | object | None = _DEFAULT,  # same convention (CLM-BR-24)
) -> FastAPI:
    """``policy_gateway`` / ``classifier`` / ``coverage_checker`` can be injected (tests, cross-service harness)."""
    settings = settings or ClaimSettings.from_env()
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
    service_token = ServiceTokenProvider(token_service, SERVICE_NAME)
    if policy_gateway is None:
        policy_gateway = HttpPolicyGateway(
            settings.policy_service_url,
            service_token,
            timeout_seconds=settings.policy_service_timeout_seconds,
        )
    if classifier is _DEFAULT:
        classifier = None if settings.ai_backend == "off" else AgentClaimClassifier(settings.ai_backend)
    coverage_agent: CoverageCheckAgent | None = None
    if coverage_checker is _DEFAULT:
        coverage_checker = None
        coverage_agent = build_coverage_agent(settings)
        if coverage_agent is not None:
            coverage_checker = RagCoverageChecker(
                HttpWordingRetriever(
                    settings.policy_service_url, service_token, timeout_seconds=settings.coverage_timeout_seconds
                ),
                coverage_agent,
                top_k=settings.coverage_top_k,
            )
    service = ClaimApplicationService(
        uow_factory=lambda: SqlUnitOfWork(session_factory, after_commit=relay.flush),
        policy_gateway=policy_gateway,
        classifier=classifier,  # type: ignore[arg-type]
        clock=clock,
        fraud_review_amount_threshold=settings.fraud_review_amount_threshold,
        coverage_checker=coverage_checker,  # type: ignore[arg-type]
    )
    consumer = None
    if settings.messaging_backend == "rabbitmq":
        consumer = RabbitMQConsumer(
            settings.rabbitmq_url,
            settings.events_exchange,
            settings.consumer_queue,
            service.consumed_event_types,
            service.handle_event,
            max_attempts=settings.consumer_max_attempts,
        )

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        Base.metadata.create_all(engine)
        relay.flush()
        task = None
        if settings.messaging_backend == "rabbitmq":
            task = asyncio.create_task(_relay_loop(relay, settings.outbox_relay_interval_seconds))
        if consumer:
            consumer.start()
        logger.info(
            "service started",
            extra={
                "version": __version__,
                "ai_backend": settings.ai_backend,
                "coverage_check": coverage_checker is not None,
                "coverage_backend": settings.effective_coverage_backend,
                "coverage_provider": settings.coverage_ai_provider if coverage_agent and coverage_agent.model else None,
                "coverage_model": coverage_agent.model if coverage_agent else None,
            },
        )
        try:
            yield
        finally:
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            if consumer:
                consumer.stop()
            publisher.close()
            engine.dispose()
            logger.info("service stopped")

    app = FastAPI(
        title="claim-service",
        version=__version__,
        description="Claim submission, AI triage and adjudication lifecycle. Spec: services/claim-service/specs.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.publisher = publisher
    app.state.outbox_relay = relay
    app.state.token_service = token_service
    app.state.claim_service = service

    app.add_middleware(CorrelationIdMiddleware)
    install_exception_handlers(app)
    for router in (routes.claims, routes.health):
        app.include_router(router)
    return app


def run() -> None:  # pragma: no cover - entry point
    import uvicorn

    uvicorn.run("claim_service.main:create_app", factory=True, host="0.0.0.0", port=8003)  # noqa: S104  # nosec B104 - container entrypoint


if __name__ == "__main__":  # pragma: no cover
    run()

__all__ = ["SERVICE_NAME", "create_app"]
