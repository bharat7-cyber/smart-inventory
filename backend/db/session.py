"""
db/session.py
Async session factory shared by FastAPI request handlers (via get_db, in
db/database.py — not modified here) and by background workers that run
outside the request lifecycle (e.g. DetectionService's pipeline executor).

PRODUCTION SHELL — wire DATABASE_URL to your real Postgres/MySQL DSN.
This module intentionally does not redefine get_db() to avoid clashing
with the existing db/database.py dependency used by api/routes/barcode.py
and friends. It only adds what that module is missing: a way to open a
short-lived session from code that has no Request/Depends context.
"""
from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.config import settings
from core.logger import logger

_DATABASE_URL = getattr(settings, "DATABASE_URL", "sqlite+aiosqlite:///./smart_inventory.db")

# SQLite's default pool (SingletonThreadPool/StaticPool) doesn't accept
# pool_size/max_overflow — those are Postgres/MySQL QueuePool options. Only
# pass them for non-SQLite backends so this works against either without
# the caller having to know which DSN settings.DATABASE_URL points at.
_engine_kwargs = {"pool_pre_ping": True}
if not _DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["pool_size"] = getattr(settings, "DB_POOL_SIZE", 10)
    _engine_kwargs["max_overflow"] = getattr(settings, "DB_MAX_OVERFLOW", 20)

_engine = create_async_engine(_DATABASE_URL, **_engine_kwargs)

_SessionLocal = async_sessionmaker(
    bind=_engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


@asynccontextmanager
async def background_session() -> AsyncIterator[AsyncSession]:
    """
    Short-lived session for background/worker code (no Depends/Request
    available). Always closes the session and rolls back on error so one
    failed background job can't poison a pooled connection.

    Usage:
        async with background_session() as db:
            await inventory_service.run_expiry_check(db)
    """
    session = _SessionLocal()
    try:
        yield session
    except Exception as exc:
        await session.rollback()
        logger.error(f"Background DB session rolled back due to error: {exc}")
        raise
    finally:
        await session.close()
