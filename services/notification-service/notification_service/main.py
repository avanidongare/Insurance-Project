"""App factory and composition root for notification-service."""

import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI

from insurance_shared.audit import AccessAuditor
from insurance_shared.clock import utcnow
from insurance_shared.db import create_db_engine, create_session_factory
from insurance_shared.fastapi_audit import AccessAuditMiddleware, access_log_router
from insurance_shared.fastapi_errors import install_exception_handlers
from insurance_shared.http_guard import GuardPolicy, RouteRule, SecurityGuardMiddleware
from insurance_shared.logging import configure_logging
from insurance_shared.messaging.consumer import RabbitMQConsumer
from insurance_shared.middleware import CorrelationIdMiddleware
from insurance_shared.security import TokenService, TokenSettings
from notification_service import SERVICE_NAME, __version__
from notification_service.api import routes
from notification_service.application.ports import Clock, Sender
from notification_service.application.services import NotificationApplicationService
from notification_service.config import NotificationSettings
from notification_service.domain.entities import Channel
from notification_service.infrastructure.orm import AccessAuditRow, Base
from notification_service.infrastructure.repositories import SqlUnitOfWork
from notification_service.infrastructure.senders import LoggingSender

logger = logging.getLogger(__name__)

SECURITY_ROUTES: tuple[RouteRule, ...] = ()  # SEC-15: default rate limit only


def create_app(
    settings: NotificationSettings | None = None,
    clock: Clock = utcnow,
    senders: dict[Channel, Sender] | None = None,
) -> FastAPI:
    settings = settings or NotificationSettings.from_env()
    configure_logging(settings.service_name, settings.log_level, settings.env)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    token_service = TokenService(
        TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience, settings.jwt_expires_minutes)
    )
    senders = senders or {Channel.EMAIL: LoggingSender("EMAIL"), Channel.SMS: LoggingSender("SMS")}
    service = NotificationApplicationService(
        uow_factory=lambda: SqlUnitOfWork(session_factory), senders=senders, clock=clock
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
        if consumer:
            consumer.start()
        logger.info("service started", extra={"version": __version__})
        try:
            yield
        finally:
            if consumer:
                consumer.stop()
            engine.dispose()
            logger.info("service stopped")

    app = FastAPI(
        title="notification-service",
        version=__version__,
        description="Customer notifications from domain events and the in-app inbox "
        "(spec: services/notification-service).",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.token_service = token_service
    app.state.notification_service = service

    app.state.access_auditor = AccessAuditor(session_factory, AccessAuditRow, clock)  # SEC-12, NOT-BR-14

    app.add_middleware(SecurityGuardMiddleware, policy=GuardPolicy.from_settings(settings, SECURITY_ROUTES))
    app.add_middleware(AccessAuditMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    install_exception_handlers(app)
    for router in (routes.notifications, routes.health, access_log_router()):
        app.include_router(router)
    return app


def run() -> None:  # pragma: no cover - entry point
    import uvicorn

    uvicorn.run("notification_service.main:create_app", factory=True, host="0.0.0.0", port=8006)  # noqa: S104  # nosec B104 - container entrypoint


if __name__ == "__main__":  # pragma: no cover
    run()

__all__ = ["SERVICE_NAME", "create_app"]
