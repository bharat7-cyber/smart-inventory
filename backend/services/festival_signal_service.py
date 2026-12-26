"""
services/festival/festival_signal_service.py
Async-safe bridge between confirmed-sale events (from DetectionService's
background pipeline) and the existing FestivalService, which is written
against a SYNC SQLAlchemy Session (see services/festival_service.py).

Rather than rewrite FestivalService to async (a larger, riskier change),
this service runs the sync repository call in a worker thread via
asyncio.to_thread, so DetectionService's async background job can call it
without blocking its event loop, and FestivalService itself is untouched.

PRODUCTION SHELL — `_resolve_product_id` assumes a Product table lookup by
name; replace with your real product-resolution logic if product_id is
available earlier in the pipeline (it usually will be, once the catalog/
barcode stages resolve identity — wiring that through is a follow-up once
db.models.Product is finalized).
"""
import asyncio
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.logger import logger
from services.festival_service import FestivalService

try:
    from db.models import Product  # type: ignore
    _PRODUCT_MODEL_AVAILABLE = True
except ImportError:
    _PRODUCT_MODEL_AVAILABLE = False

try:
    from db.session_sync import SyncSessionLocal  # type: ignore
    _SYNC_SESSION_AVAILABLE = True
except ImportError:
    _SYNC_SESSION_AVAILABLE = False
    logger.warning(
        "db.session_sync.SyncSessionLocal not found — festival_signal_service "
        "will no-op until a sync session factory is wired up."
    )


class FestivalSignalService:

    async def record_sale_signal(self, product_name: str) -> None:
        """
        Called from DetectionService's background executor after a
        confirmed line crossing. Feeds the sale into the active festival's
        real-time depletion metrics by delegating to
        FestivalService.aggregate_realtime_metrics(), which recomputes
        depletion rate / festival demand index for all tracked products.

        We recompute the aggregate rather than incrementing a single
        product's counter directly, since FestivalProductAnalytics derives
        closing_stock from live shelf stock (via _get_current_shelf_stock)
        rather than being incremented event-by-event — this keeps the
        signal consistent with how FestivalService already works instead
        of introducing a second, divergent accounting path.
        """
        if not _SYNC_SESSION_AVAILABLE:
            logger.debug(
                f"Festival signal for '{product_name}' dropped — "
                "no sync session factory configured."
            )
            return

        try:
            await asyncio.to_thread(self._run_sync, product_name)
        except Exception as exc:
            logger.error(f"Festival signal job failed for '{product_name}': {exc}")

    def _run_sync(self, product_name: str) -> None:
        db: Session = SyncSessionLocal()
        try:
            service = FestivalService(db)
            service.aggregate_realtime_metrics()
            logger.debug(f"Festival real-time metrics refreshed (triggered by '{product_name}')")
        finally:
            db.close()

    def _resolve_product_id(self, db: Session, product_name: str) -> Optional[int]:
        if not _PRODUCT_MODEL_AVAILABLE:
            return None
        row = db.execute(
            select(Product).where(Product.name.ilike(product_name))
        ).scalar_one_or_none()
        return row.id if row else None


festival_signal_service = FestivalSignalService()
