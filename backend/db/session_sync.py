"""
db/session_sync.py
Sync SQLAlchemy session factory — exists ONLY because services/festival_service.py
(pre-existing, not modified here) is written against a sync Session rather
than AsyncSession. Every other new module in this upgrade uses the async
factory in db/session.py; this file is a deliberately small, isolated
exception so the sync/async boundary stays explicit instead of leaking
sync calls into async code paths.

PRODUCTION SHELL — point SYNC_DATABASE_URL at the same physical database as
the async engine in db/session.py (same DSN, sync driver instead of async
driver, e.g. postgresql:// instead of postgresql+asyncpg://).
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.config import settings

_SYNC_DATABASE_URL = getattr(settings, "SYNC_DATABASE_URL", "sqlite:///./smart_inventory.db")

_sync_engine_kwargs = {"pool_pre_ping": True}
if not _SYNC_DATABASE_URL.startswith("sqlite"):
    _sync_engine_kwargs["pool_size"] = getattr(settings, "DB_POOL_SIZE", 10)
    _sync_engine_kwargs["max_overflow"] = getattr(settings, "DB_MAX_OVERFLOW", 20)

_sync_engine = create_engine(_SYNC_DATABASE_URL, **_sync_engine_kwargs)

SyncSessionLocal = sessionmaker(bind=_sync_engine, expire_on_commit=False)
