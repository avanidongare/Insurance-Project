"""App factory and composition root for fraud-service."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI

from fraud_service import SERVICE_NAME, __version__
from fraud_service.api import routes
from fraud_service.application.ports import Clock, FraudAssessor
from fraud_service.application.services import FraudApplicationService
from fraud_service.config import FraudSettings
from fraud_service.infrastructure.assessor import AgentFraudAssessor
from fraud_service.infrastructure.orm import AccessAuditRow, Base, OutboxEventRow
from fraud_service.infrastructure.repositories import SqlUnitOfWork
from insurance_ai.base import JSONLLMClient, default_llm_client
from insurance_ai.fraud_detection import FraudDetectionAgent
from insurance_shared.audit import AccessAuditor
from insurance_shared.clock import utcnow
from insurance_shared.db import create_db_engine, create_session_factory
from insurance_shared.fastapi_audit import AccessAuditMiddleware, access_log_router
from insurance_shared.fastapi_errors import install_exception_handlers
from insurance_shared.http_guard import GuardPolicy, RouteRule, SecurityGuardMiddleware
from insurance_shared.logging import configure_logging
from insurance_shared.messaging import OutboxRelay, build_publisher
from insurance_shared.messaging.consumer import RabbitMQConsumer
from insurance_shared.middleware import CorrelationIdMiddleware
from insurance_shared.security import TokenService, TokenSettings

logger = logging.getLogger(__name__)

SECURITY_ROUTES: tuple[RouteRule, ...] = ()  # SEC-15: default rate limit only


async def _relay_loop(relay: OutboxRelay, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(relay.flush)
        except Exception:  # keep the loop alive no matter what
            logger.exception("outbox relay iteration failed")


def _llm(settings: FraudSettings) -> JSONLLMClient | None:
    """skill.md AI-PROV-01 / FRD-BR-04: the scorer's LLM client; None on the rules backend."""
    if settings.effective_backend not in {"llm", "claude"}:
        return None
    return default_llm_client(
        provider=settings.ai_provider, model=settings.ai_model, azure_endpoint=settings.azure_openai_endpoint
    )


def create_app(
    settings: FraudSettings | None = None, clock: Clock = utcnow, assessor: FraudAssessor | None = None
) -> FastAPI:
    settings = settings or FraudSettings.from_env()
    configure_logging(settings.service_name, settings.log_level, settings.env)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    publisher = build_publisher(settings.messaging_backend, settings.rabbitmq_url, settings.events_exchange)
    relay = OutboxRelay(session_factory, OutboxEventRow, publisher)
    token_service = TokenService(
        TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience, settings.jwt_expires_minutes)
    )
    auditor = AccessAuditor(session_factory, AccessAuditRow, clock)  # SEC-12, FRD-BR-14
    if assessor is None:
        llm = _llm(settings)
        assessor = AgentFraudAssessor(
            settings.effective_backend,
            settings.fraud_review_amount_threshold,
            settings.fraud_risk_score_threshold,
            agent_factory=lambda backend, thresholds: FraudDetectionAgent(
                backend=backend, thresholds=thresholds, llm=llm if backend != "rules" else None
            ),
            recorder=auditor,
        )
    service = FraudApplicationService(
        uow_factory=lambda: SqlUnitOfWork(session_factory, after_commit=relay.flush), assessor=assessor, clock=clock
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
        logger.info("service started", extra={"version": __version__, "ai_backend": settings.effective_backend})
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
        title="fraud-service",
        version=__version__,
        description="Fraud scoring, re-assessment on new evidence and human review (spec: services/fraud-service).",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.publisher = publisher
    app.state.outbox_relay = relay
    app.state.token_service = token_service
    app.state.fraud_service = service

    app.state.access_auditor = auditor

    app.add_middleware(SecurityGuardMiddleware, policy=GuardPolicy.from_settings(settings, SECURITY_ROUTES))
    app.add_middleware(AccessAuditMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    install_exception_handlers(app)
    for router in (routes.fraud, routes.health, access_log_router()):
        app.include_router(router)
    return app


def run() -> None:  # pragma: no cover - entry point
    import uvicorn

    uvicorn.run("fraud_service.main:create_app", factory=True, host="0.0.0.0", port=8005)  # noqa: S104  # nosec B104 - container entrypoint


if __name__ == "__main__":  # pragma: no cover
    run()

__all__ = ["SERVICE_NAME", "create_app"]
