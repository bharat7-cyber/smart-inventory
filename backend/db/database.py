"""
db/database.py
Async SQLAlchemy engine, session factory, and table initialisation.
"""
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import sessionmaker
from core.config import settings
from core.logger import logger
from db.models import Base

# ── Async engine (SQLite via aiosqlite) ───────────────────────
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,           # Set True for SQL debug logging
    connect_args={"check_same_thread": False},
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def init_db():
    """Create all tables if they don't exist."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables initialised")


async def get_db() -> AsyncSession:
    """FastAPI dependency — yields a DB session and ensures cleanup."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
