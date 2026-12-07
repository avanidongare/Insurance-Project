"""App factory and composition root for document-service."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI

from document_service import SERVICE_NAME, __version__
from document_service.api import routes
from document_service.application.ports import Clock, DocumentValidator
from document_service.application.services import DocumentApplicationService, UploadLimits
from document_service.config import DocumentSettings
from document_service.infrastructure.orm import AccessAuditRow, Base, OutboxEventRow
from document_service.infrastructure.repositories import SqlUnitOfWork
from document_service.infrastructure.storage import LocalFileStorage
from document_service.infrastructure.text_extraction import PypdfTextExtractor
from document_service.infrastructure.validator import AgentDocumentValidator
from insurance_ai.base import JSONLLMClient, default_llm_client
from insurance_shared.audit import AccessAuditor
from insurance_shared.clock import utcnow
from insurance_shared.db import add_missing_columns, create_db_engine, create_session_factory
from insurance_shared.fastapi_audit import AccessAuditMiddleware, access_log_router
from insurance_shared.fastapi_errors import install_exception_handlers
from insurance_shared.http_guard import GuardPolicy, RouteRule, SecurityGuardMiddleware
from insurance_shared.logging import configure_logging
from insurance_shared.messaging import OutboxRelay, build_publisher
from insurance_shared.messaging.consumer import RabbitMQConsumer
from insurance_shared.middleware import CorrelationIdMiddleware
from insurance_shared.security import TokenService, TokenSettings

logger = logging.getLogger(__name__)


def security_routes(settings: DocumentSettings) -> tuple[RouteRule, ...]:
    """SEC-15 / DOC-BR-20: uploads are multipart, may be as large as an allowed file, and run the AI validator."""
    return (
        RouteRule(
            "POST",
            r"/api/v1/claims/[^/]+/documents",
            bucket="ai",
            max_bytes=settings.max_upload_bytes + 1_048_576,
            multipart=True,
        ),
    )


_DEFAULT = object()


async def _relay_loop(relay: OutboxRelay, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(relay.flush)
        except Exception:  # keep the loop alive no matter what
            logger.exception("outbox relay iteration failed")


def _llm(settings: DocumentSettings) -> JSONLLMClient | None:
    """skill.md AI-PROV-01 / DOC-BR-18: the validator's LLM client; None on the rules backend."""
    if settings.ai_backend not in {"llm", "claude"}:
        return None
    return default_llm_client(
        provider=settings.ai_provider, model=settings.ai_model, azure_endpoint=settings.azure_openai_endpoint
    )


def create_app(
    settings: DocumentSettings | None = None,
    clock: Clock = utcnow,
    validator: DocumentValidator | object | None = _DEFAULT,  # _DEFAULT -> from settings; None -> no AI
) -> FastAPI:
    settings = settings or DocumentSettings.from_env()
    configure_logging(settings.service_name, settings.log_level, settings.env)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    auditor = AccessAuditor(session_factory, AccessAuditRow, clock)  # SEC-12, DOC-BR-19
    storage = LocalFileStorage(settings.document_root)
    publisher = build_publisher(settings.messaging_backend, settings.rabbitmq_url, settings.events_exchange)
    relay = OutboxRelay(session_factory, OutboxEventRow, publisher)
    token_service = TokenService(
        TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience, settings.jwt_expires_minutes)
    )
    if validator is _DEFAULT:
        validator = (
            None
            if settings.ai_backend == "off"
            else AgentDocumentValidator(settings.ai_backend, llm=_llm(settings), recorder=auditor)
        )
    service = DocumentApplicationService(
        uow_factory=lambda: SqlUnitOfWork(session_factory, after_commit=relay.flush),
        storage=storage,
        extractor=PypdfTextExtractor(),
        validator=validator,  # type: ignore[arg-type]
        clock=clock,
        limits=UploadLimits(settings.max_upload_bytes, settings.max_documents_per_claim),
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
        add_missing_columns(engine, Base.metadata)  # additive columns for existing databases (v1.1)
        relay.flush()
        task = None
        if settings.messaging_backend == "rabbitmq":
            task = asyncio.create_task(_relay_loop(relay, settings.outbox_relay_interval_seconds))
        if consumer:
            consumer.start()
        logger.info("service started", extra={"version": __version__, "ai_backend": settings.ai_backend})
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
        title="document-service",
        version=__version__,
        description="Claim document upload, validation and secure download. Spec: services/document-service/specs.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.storage = storage
    app.state.publisher = publisher
    app.state.outbox_relay = relay
    app.state.token_service = token_service
    app.state.document_service = service

    app.state.access_auditor = auditor

    app.add_middleware(SecurityGuardMiddleware, policy=GuardPolicy.from_settings(settings, security_routes(settings)))
    app.add_middleware(AccessAuditMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    install_exception_handlers(app)
    for router in (routes.documents, routes.health, access_log_router()):
        app.include_router(router)
    return app


def run() -> None:  # pragma: no cover - entry point
    import uvicorn

    uvicorn.run("document_service.main:create_app", factory=True, host="0.0.0.0", port=8004)  # noqa: S104  # nosec B104 - container entrypoint


if __name__ == "__main__":  # pragma: no cover
    run()

__all__ = ["SERVICE_NAME", "create_app"]
