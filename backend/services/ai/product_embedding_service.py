"""
services/ai/product_embedding_service.py
Manages reference CLIP embeddings for ACTIVE INVOICE products — i.e. the
images captured/ingested as "this is what product X looks like" for the
invoice currently being verified on the line.

NOTE (matches the existing comment in product_verification_service.py):
This is intentionally a *separate* table/concern from the 55K catalog
managed by EmbeddingsManager. The catalog answers "what product is this
globally"; this service answers "does this crop match the specific
references we have on file for the product named on today's invoice"
(including barcode-confirmed references, which verify_crop() treats as
ground truth).

PRODUCTION SHELL — table `invoice_product_embeddings` assumed; adjust to
your real schema/ORM model when wiring against the live DB.
"""
from typing import Dict, List, Optional

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logger import logger
from db.session import background_session

try:
    from db.models import InvoiceProductEmbedding  # type: ignore
    _MODEL_AVAILABLE = True
except ImportError:
    _MODEL_AVAILABLE = False
    logger.warning(
        "db.models.InvoiceProductEmbedding not found — "
        "product_embedding_service running in degraded (cache-only) mode."
    )


class ProductEmbeddingService:
    """
    Reference embedding cache for invoice products.

    `get_embeddings_for_product` is called synchronously from the
    frame-processing hot path in product_verification_service.py, so results
    are cached in-process and refreshed lazily — we never want a per-frame
    DB round trip on the verification critical path.
    """

    def __init__(self):
        # product_name (normalized) -> list of {"embedding": np.ndarray, "source": str}
        self._cache: Dict[str, List[dict]] = {}

    @staticmethod
    def _key(product_name: str) -> str:
        return (product_name or "").strip().lower()

    def get_embeddings_for_product(self, product_name: str) -> List[dict]:
        """
        Synchronous, cache-only read — safe to call from the per-frame hot
        path. Returns [] if nothing has been cached/loaded yet for this
        product (caller falls back to zero-shot text similarity).
        """
        return self._cache.get(self._key(product_name), [])

    def prime_cache(self, product_name: str, refs: List[dict]) -> None:
        """
        Populate the cache for a product. Each ref: {"embedding": np.ndarray,
        "source": str}. Call this once per shift/invoice-activation
        (e.g. when set_active_invoice_product is called) rather than per frame.
        """
        self._cache[self._key(product_name)] = refs
        logger.info(f"Primed {len(refs)} reference embedding(s) for '{product_name}'")

    def invalidate(self, product_name: Optional[str] = None) -> None:
        if product_name is None:
            self._cache.clear()
        else:
            self._cache.pop(self._key(product_name), None)

    async def load_from_db(self, product_name: str, db: Optional[AsyncSession] = None) -> List[dict]:
        """
        Async DB-backed load — call this from an async context (e.g. the
        invoice-activation endpoint, or DetectionService's background
        executor) to (re)populate the cache before the live session starts.
        """
        if not _MODEL_AVAILABLE:
            return self.get_embeddings_for_product(product_name)

        async def _query(session: AsyncSession) -> List[dict]:
            stmt = select(InvoiceProductEmbedding).where(
                InvoiceProductEmbedding.product_name.ilike(product_name)
            )
            rows = (await session.execute(stmt)).scalars().all()
            refs = []
            for row in rows:
                emb = np.frombuffer(row.embedding, dtype=np.float32).copy()
                refs.append({"embedding": emb, "source": row.source or ""})
            return refs

        try:
            if db is not None:
                refs = await _query(db)
            else:
                async with background_session() as session:
                    refs = await _query(session)
        except Exception as exc:
            logger.error(f"Failed to load reference embeddings for '{product_name}': {exc}")
            refs = []

        self.prime_cache(product_name, refs)
        return refs


product_embedding_service = ProductEmbeddingService()
