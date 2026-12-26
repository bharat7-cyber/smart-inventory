"""
core/logger.py
Centralised logging via loguru.
Writes to stdout and a rotating log file.
"""
import sys
from loguru import logger
from core.config import settings

LOG_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
    "<level>{message}</level>"
)


def setup_logging():
    logger.remove()  # Remove default handler
    logger.add(sys.stdout, format=LOG_FORMAT, level=settings.LOG_LEVEL, colorize=True)
    logger.add(
        "logs/app_{time:YYYY-MM-DD}.log",
        format=LOG_FORMAT,
        level=settings.LOG_LEVEL,
        rotation="00:00",      # New file each midnight
        retention="30 days",
        compression="zip",
    )
    logger.info("Logging initialised — level={}", settings.LOG_LEVEL)


# Call once on import
import os
os.makedirs("logs", exist_ok=True)
setup_logging()
