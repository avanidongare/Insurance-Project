"""App factory and composition root for customer-service."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI

from customer_service import SERVICE_NAME, __version__
from customer_service.api import routes
from customer_service.application.ports import Clock
from customer_service.application.services import CustomerApplicationService, SecurityPolicy
from customer_service.config import CustomerSettings
from customer_service.infrastructure.identity import HmacIdentityHasher
from customer_service.infrastructure.orm import AccessAuditRow, Base, OutboxEventRow
from customer_service.infrastructure.repositories import SqlUnitOfWork
from insurance_shared.audit import AccessAuditor
from insurance_shared.db import create_db_engine, create_session_factory
from insurance_shared.fastapi_audit import AccessAuditMiddleware, access_log_router
from insurance_shared.fastapi_errors import install_exception_handlers
from insurance_shared.http_guard import GuardPolicy, RouteRule, SecurityGuardMiddleware
from insurance_shared.logging import configure_logging
from insurance_shared.messaging import OutboxRelay, build_publisher
from insurance_shared.middleware import CorrelationIdMiddleware
from insurance_shared.security import PasswordHasher, TokenService, TokenSettings

logger = logging.getLogger(__name__)

SECURITY_ROUTES: tuple[RouteRule, ...] = (  # SEC-15
    RouteRule("POST", "/api/v1/auth/token", bucket="auth"),
    RouteRule("POST", "/api/v1/customers", bucket="auth"),
    RouteRule("POST", "/api/v1/customers/me/kyc", bucket="ai"),
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def _relay_loop(relay: OutboxRelay, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(relay.flush)
        except Exception:  # keep the loop alive no matter what
            logger.exception("outbox relay iteration failed")


def create_app(settings: CustomerSettings | None = None, clock: Clock = _utcnow) -> FastAPI:
    settings = settings or CustomerSettings.from_env()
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
    service = CustomerApplicationService(
        uow_factory=lambda: SqlUnitOfWork(session_factory, after_commit=relay.flush),
        hasher=PasswordHasher(settings.password_hash_iterations),
        tokens=token_service,
        clock=clock,
        policy=SecurityPolicy(
            max_failed_attempts=settings.login_max_failed_attempts,
            lockout=timedelta(minutes=settings.login_lockout_minutes),
        ),
        identity_hasher=HmacIdentityHasher(settings.kyc_hash_key.get_secret_value()),
    )

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        Base.metadata.create_all(engine)
        if settings.bootstrap_admin_email and settings.bootstrap_admin_password:
            created = service.ensure_bootstrap_admin(
                settings.bootstrap_admin_email, settings.bootstrap_admin_password.get_secret_value()
            )
            logger.info("bootstrap admin checked", extra={"admin_created": created})
        relay.flush()
        task = None
        if settings.messaging_backend == "rabbitmq":
            task = asyncio.create_task(_relay_loop(relay, settings.outbox_relay_interval_seconds))
        logger.info("service started", extra={"version": __version__})
        try:
            yield
        finally:
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            publisher.close()
            engine.dispose()
            logger.info("service stopped")

    app = FastAPI(
        title="customer-service",
        version=__version__,
        description="Customer registration, profiles and identity (JWT issuer). Spec: services/customer-service/specs.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.publisher = publisher
    app.state.outbox_relay = relay
    app.state.token_service = token_service
    app.state.customer_service = service
    app.state.access_auditor = AccessAuditor(session_factory, AccessAuditRow, clock)  # SEC-12

    app.add_middleware(SecurityGuardMiddleware, policy=GuardPolicy.from_settings(settings, SECURITY_ROUTES))
    app.add_middleware(AccessAuditMiddleware)  # inside CorrelationIdMiddleware: correlation id already set
    app.add_middleware(CorrelationIdMiddleware)
    install_exception_handlers(app)
    for router in (routes.auth, routes.customers, routes.staff, routes.internal, routes.health, access_log_router()):
        app.include_router(router)
    return app


def run() -> None:  # pragma: no cover - entry point
    import uvicorn

    uvicorn.run("customer_service.main:create_app", factory=True, host="0.0.0.0", port=8001)  # noqa: S104  # nosec B104 - container entrypoint must listen on all interfaces


if __name__ == "__main__":  # pragma: no cover
    run()

__all__ = ["SERVICE_NAME", "create_app"]
