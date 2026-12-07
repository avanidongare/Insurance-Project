"""insurance_shared.db.add_missing_columns: additive schema evolution for existing databases."""

from pathlib import Path

import pytest
from sqlalchemy import Boolean, Integer, MetaData, String, false, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from insurance_shared.db import add_missing_columns, create_db_engine


def _old_table(engine) -> None:  # type: ignore[no-untyped-def]
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, name VARCHAR(20) NOT NULL)"))
        conn.execute(text("INSERT INTO items (id, name) VALUES (1, 'old row')"))


def test_adds_server_default_and_nullable_columns_to_existing_rows(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'x.db').as_posix()}")
    _old_table(engine)

    class Base(DeclarativeBase):
        pass

    class Item(Base):
        __tablename__ = "items"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        name: Mapped[str] = mapped_column(String(20), nullable=False)
        flag: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
        note: Mapped[str | None] = mapped_column(String(50), nullable=True)

    assert add_missing_columns(engine, Base.metadata) == ["items.flag", "items.note"]
    assert {c["name"] for c in inspect(engine).get_columns("items")} == {"id", "name", "flag", "note"}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT flag, note FROM items")).one() == (0, None)  # existing row backfilled
    assert add_missing_columns(engine, Base.metadata) == []  # idempotent


def test_refuses_columns_that_need_a_backfill(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'x.db').as_posix()}")
    _old_table(engine)

    class Base(DeclarativeBase):
        metadata = MetaData()

    class Item(Base):
        __tablename__ = "items"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        name: Mapped[str] = mapped_column(String(20), nullable=False)
        required: Mapped[str] = mapped_column(String(5), nullable=False)  # no server default

    with pytest.raises(RuntimeError, match=r"items\.required"):
        add_missing_columns(engine, Base.metadata)
