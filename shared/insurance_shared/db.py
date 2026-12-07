"""SQLAlchemy helpers shared by all services (skill.md §6)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import DateTime, Engine, Integer, MetaData, String, Text, create_engine, event, inspect, text
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, sessionmaker
from sqlalchemy.schema import CreateColumn
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator[datetime]):
    """Stores timezone-aware datetimes as UTC; always returns aware UTC values (SQLite drops tzinfo)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetimes are not allowed; use datetime.now(UTC)")
        return value.astimezone(UTC).replace(tzinfo=None) if dialect.name == "sqlite" else value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def create_db_engine(database_url: str, **kwargs: Any) -> Engine:
    """Create an engine; for SQLite ensures the directory exists and enables foreign keys."""
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        path = database_url.split("///", 1)[-1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url, connect_args=connect_args, future=True, **kwargs)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def add_missing_columns(engine: Engine, metadata: MetaData) -> list[str]:
    """Additive schema evolution for existing databases until Alembic lands (roadmap M7).

    ``create_all`` creates missing tables but never alters existing ones. This adds columns that the models declare and
    an existing table lacks. Only additive, backfill-free changes are allowed: the column must be nullable or have a
    server default, otherwise this raises instead of guessing. Returns ``"table.column"`` for each column added.
    """
    inspector = inspect(engine)
    added: list[str] = []
    with engine.begin() as conn:
        for table in metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                if column.primary_key or (not column.nullable and column.server_default is None):
                    raise RuntimeError(f"cannot add {table.name}.{column.name} without a migration")
                ddl = CreateColumn(column).compile(dialect=engine.dialect)
                quoted = engine.dialect.identifier_preparer.quote(table.name)
                # Identifiers come from the service's own ORM metadata, never from input.
                conn.execute(text(f"ALTER TABLE {quoted} ADD COLUMN {ddl}"))  # nosec B608
                added.append(f"{table.name}.{column.name}")
    return added


def create_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


class OutboxEventMixin:
    """Columns of the transactional outbox table (ADR-002). Combine with a service's declarative Base."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ProcessedEventMixin:
    """Consumer idempotency table (AR-07): one row per handled ``event_id``."""

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
