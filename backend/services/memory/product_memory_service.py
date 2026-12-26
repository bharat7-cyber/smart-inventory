"""
services/memory/product_memory_service.py
Long-term "we have seen this before and know what it is" memory layer.

Distinct from embeddings_manager's snapshot FAISS index:
  - snapshot FAISS  -> "does this crop look like a crop we've seen" (vector similarity only)
  - product_memory  -> "what did we ultimately DECIDE that crop was, and how
                        confident are we, after fusing every signal we had
                        at the time (catalog, snapshot, barcode, global search)"

This is the system's durable record of identification outcomes. Its main
job is to short-circuit expensive stages (global search especially) the
next time a visually-similar crop shows up: check memory first, and only
fall through to global search if memory has no confident answer yet.

PRODUCTION SHELL — table `product_memory` assumed; adjust to your real
schema/ORM model when wiring against the live DB.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logger import logger
from db.session import background_session

try:
    from db.models import ProductMemory  # type: ignore
    _MODEL_AVAILABLE = True
except ImportError:
    _MODEL_AVAILABLE = False
    logger.warning(
        "db.models.ProductMemory not found — product_memory_service "
        "running in degraded (in-process cache only) mode."
    )

# A memory entry below this confidence is treated as "not confident enough
# to skip global search" even if it exists.
_MEMORY_CONFIDENCE_FLOOR = 0.55

# How many times a given visual cluster must be confirmed before memory
# is allowed to short-circuit global search entirely.
_MIN_CONFIRMATIONS_TO_SKIP_GLOBAL_SEARCH = 2


@dataclass
class MemoryEntry:
    product_name: str
    confidence: float
    confirmations: int
    last_seen_source: str
    last_seen_at: datetime


class ProductMemoryService:

    def __init__(self):
        # snapshot_cluster_key -> MemoryEntry (in-process fast cache,
        # backed by the DB for durability across restarts)
        self._cache: dict = {}

    async def lookup(
        self,
        cluster_key: str,
        db: Optional[AsyncSession] = None,
    ) -> Optional[MemoryEntry]:
        """
        cluster_key: a stable identifier for "this visual thing" — typically
        the catalog product_id once known, or a snapshot cluster id before
        a product_id has been assigned.
        """
        if cluster_key in self._cache:
            return self._cache[cluster_key]

        if not _MODEL_AVAILABLE:
            return None

        async def _query(session: AsyncSession) -> Optional[MemoryEntry]:
            row = (
                await session.execute(
                    select(ProductMemory).where(ProductMemory.cluster_key == cluster_key)
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            return MemoryEntry(
                product_name=row.product_name,
                confidence=row.confidence,
                confirmations=row.confirmations,
                last_seen_source=row.last_seen_source,
                last_seen_at=row.last_seen_at,
            )

        try:
            if db is not None:
                entry = await _query(db)
            else:
                async with background_session() as session:
                    entry = await _query(session)
        except Exception as exc:
            logger.error(f"Product memory lookup failed for '{cluster_key}': {exc}")
            return None

        if entry:
            self._cache[cluster_key] = entry
        return entry

    def should_skip_global_search(self, entry: Optional[MemoryEntry]) -> bool:
        if entry is None:
            return False
        return (
            entry.confidence >= _MEMORY_CONFIDENCE_FLOOR
            and entry.confirmations >= _MIN_CONFIRMATIONS_TO_SKIP_GLOBAL_SEARCH
        )

    async def record_identification(
        self,
        cluster_key: str,
        product_name: str,
        confidence: float,
        source: str,
        db: Optional[AsyncSession] = None,
    ) -> None:
        """
        Called from the background executor after ANY identification stage
        resolves a crop (fallback catalog, snapshot, or global search), so
        memory keeps strengthening over time without re-paying the cost of
        slow stages for repeat products.
        """
        now = datetime.utcnow()
        existing = self._cache.get(cluster_key)
        if existing and existing.product_name == product_name:
            existing.confirmations += 1
            existing.confidence = max(existing.confidence, confidence)
            existing.last_seen_source = source
            existing.last_seen_at = now
        else:
            self._cache[cluster_key] = MemoryEntry(
                product_name=product_name,
                confidence=confidence,
                confirmations=1,
                last_seen_source=source,
                last_seen_at=now,
            )

        if not _MODEL_AVAILABLE:
            return

        async def _persist(session: AsyncSession) -> None:
            row = (
                await session.execute(
                    select(ProductMemory).where(ProductMemory.cluster_key == cluster_key)
                )
            ).scalar_one_or_none()
            if row is None:
                row = ProductMemory(
                    cluster_key=cluster_key,
                    product_name=product_name,
                    confidence=confidence,
                    confirmations=1,
                    last_seen_source=source,
                    last_seen_at=now,
                )
                session.add(row)
            else:
                row.confirmations += 1
                row.confidence = max(row.confidence, confidence)
                row.last_seen_source = source
                row.last_seen_at = now
                row.product_name = product_name
            await session.commit()

        try:
            if db is not None:
                await _persist(db)
            else:
                async with background_session() as session:
                    await _persist(session)
        except Exception as exc:
            logger.error(f"Failed to persist product memory for '{cluster_key}': {exc}")


product_memory_service = ProductMemoryService()
