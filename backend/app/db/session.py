"""Async SQLAlchemy engine and session factory (SQLite)."""

from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _ensure_sqlite_parent_dir(database_url: str) -> bool:
    """Create parent directory for file-backed SQLite DB; returns True if in-memory."""
    url = make_url(database_url)
    db_name = url.database or ""
    if not db_name or db_name == ":memory:":
        return True
    Path(db_name).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    return False


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        is_memory = _ensure_sqlite_parent_dir(settings.database_url)
        engine_kwargs: dict = {
            "connect_args": {"check_same_thread": False, "timeout": 30},
        }
        if is_memory:
            engine_kwargs["poolclass"] = StaticPool
        _engine = create_async_engine(settings.database_url, **engine_kwargs)

        @event.listens_for(_engine.sync_engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _connection_record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    return _engine


async def ensure_sqlite_schema() -> None:
    """Create all ORM tables automatically when running on SQLite (Lite mode)."""
    # Ensure all ORM models are imported before create_all
    import app.db.models  # noqa: F401

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def close_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
