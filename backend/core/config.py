"""
core/config.py
Application configuration via pydantic-settings.
Loads from .env or environment variables.
"""
from pydantic_settings import BaseSettings
from pydantic import field_validator
from typing import List
import os
from pathlib import Path


class Settings(BaseSettings):
    # ── Database ──────────────────────────────────────────────
    DATABASE_URL: str = "sqlite+aiosqlite:///./smart_inventory.db"

    # ── JWT Auth ──────────────────────────────────────────────
    SECRET_KEY: str = "change-me-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 h

    # ── Paths ─────────────────────────────────────────────────
    SNAPSHOT_DIR: str = "./snapshots"
    YOLO_MODEL_PATH: str = str(Path(__file__).resolve().parents[1] / "models" / "yolov8n.pt")

    # ── CORS ──────────────────────────────────────────────────
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:5173"

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    # ── Business Rules ────────────────────────────────────────
    DEAD_STOCK_THRESHOLD_DAYS: int = 30
    EXPIRY_ALERT_DAYS: int = 30

    # ── Logging ───────────────────────────────────────────────
    LOG_LEVEL: str = "INFO"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()

# Ensure snapshot directory exists at startup
os.makedirs(settings.SNAPSHOT_DIR, exist_ok=True)
