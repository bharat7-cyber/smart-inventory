"""
db_session.py
Synchronous database engine generator.
"""
from core.config import settings
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

database_url = getattr(settings, "DATABASE_URL", "sqlite:///./inventory.db")

# Convert async drivers to sync drivers automatically
if "sqlite+aiosqlite" in database_url:
    database_url = database_url.replace("sqlite+aiosqlite", "sqlite")
elif "postgresql+asyncpg" in database_url:
    database_url = database_url.replace("postgresql+asyncpg", "postgresql")

connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}

engine = create_engine(database_url, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def get_db():
    """Context yield generator for dependency injection chains."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()