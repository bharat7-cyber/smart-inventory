"""
services/ai/fallback/product_identification_service.py
Tier-2/3 identification fusion engine.

Pipeline order (matching the requested architecture):
    YOLO class hint
        -> 55K Catalog FAISS (embeddings_manager.search_similar_products)
        -> Snapshot Memory FAISS (embeddings_manager.search_snapshot_memory)
        -> Product Memory (durable cross-session learned identity)
        -> Global Search (reverse image search) — ONLY if run_global=True

`identify_sync` is called from DetectionService's per-frame hot path
(see detection_service.py _run_fallback_pipeline) with run_global=False,
so it must stay fast: catalog + snapshot + memory lookups only, all of
which are local FAISS/cache reads with no network I/O.

`identify_async` is the full pipeline including global search, intended
to be queued onto DetectionService's background executor rather than
awaited inline anywhere near the frame loop.
"""
import asyncio
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

from core.logger import logger
from services.ai.embeddings_manager import embeddings_manager
from services.memory.product_memory_service import product_memory_service
from services.search.global_search_service import global_product_search_service

# Floor below which even the best local signal is not considered "identified".
_FUSION_FLOOR = 0.55

# Confidence-band cutoffs for the human-readable `confidence` field.
_HIGH_CUTOFF = 0.80
_MEDIUM_CUTOFF = 0.65


@dataclass
class FusedIdentification:
    product_name: str
    fused_score: float
    confidence: str          # "high" | "medium" | "low" | "unknown"
    sources: List[str] = field(default_factory=list)
    identified: bool = False


def _confidence_band(score: float) -> str:
    if score >= _HIGH_CUTOFF:
        return "high"
    if score >= _MEDIUM_CUTOFF:
        return "medium"
    if score > 0.0:
        return "low"
    return "unknown"


class ProductIdentificationService:

    def identify_sync(
        self,
        crop: np.ndarray,
        yolo_class_hint: str = "",
        yolo_confidence: float = 0.0,
        run_global: bool = False,
    ) -> FusedIdentification:
        """
        Synchronous fast path: catalog FAISS + snapshot FAISS + in-process
        product-memory cache only. Safe to call from the per-frame thread.

        run_global is accepted for interface compatibility with the async
        caller pattern, but global search is network I/O and must NOT be
        awaited here — if run_global=True is passed on the sync path, we
        log and ignore it rather than block the frame loop.
        """
        if run_global:
            logger.warning(
                "identify_sync called with run_global=True — global search "
                "requires the async path (identify_async); ignoring on sync call."
            )

        sources: List[str] = []
        best_name = ""
        best_score = 0.0

        # 1. 55K Catalog FAISS
        try:
            catalog_hits = embeddings_manager.search_similar_products(crop, k=1)
            if catalog_hits:
                top = catalog_hits[0]
                if top.product_name and top.similarity_score > best_score:
                    best_name, best_score = top.product_name, top.similarity_score
                    sources.append("catalog_faiss")
        except Exception as exc:
            logger.error(f"Catalog FAISS lookup failed in identify_sync: {exc}")

        # 2. Snapshot Memory FAISS
        try:
            snap_hits = embeddings_manager.search_snapshot_memory(crop, k=3)
            for _snap_id, score, product_id in snap_hits:
                name = embeddings_manager._catalog_id_name_map.get(product_id, "")
                if name and score > best_score:
                    best_name, best_score = name, score
                    if "snapshot_faiss" not in sources:
                        sources.append("snapshot_faiss")
        except Exception as exc:
            logger.error(f"Snapshot FAISS lookup failed in identify_sync: {exc}")

        # 3. Product Memory (in-process cache only on the sync path — no DB I/O)
        if best_name:
            cluster_key = self._cluster_key(best_name)
            cached_entry = product_memory_service._cache.get(cluster_key)
            if cached_entry and cached_entry.confidence > best_score:
                best_name = cached_entry.product_name
                best_score = cached_entry.confidence
                sources.append("product_memory")

        # 4. Fall back to the YOLO class hint itself if nothing beat it
        if not best_name and yolo_class_hint:
            best_name = yolo_class_hint
            best_score = max(best_score, yolo_confidence * 0.5)  # discount: YOLO knows *a* class, not necessarily THIS product
            sources.append("yolo_hint")

        identified = bool(best_name) and best_score >= _FUSION_FLOOR
        return FusedIdentification(
            product_name=best_name or "unknown",
            fused_score=float(best_score),
            confidence=_confidence_band(best_score if identified else 0.0),
            sources=sources,
            identified=identified,
        )

    async def identify_async(
        self,
        crop: np.ndarray,
        yolo_class_hint: str = "",
        yolo_confidence: float = 0.0,
    ) -> FusedIdentification:
        """
        Full pipeline including global search. Run this from
        DetectionService's background executor — never inline in the frame
        loop. Persists any new identification to product_memory so future
        frames of the same item resolve locally without hitting the network.
        """
        local = await asyncio.to_thread(
            self.identify_sync, crop, yolo_class_hint, yolo_confidence, False
        )
        if local.identified and local.fused_score >= _HIGH_CUTOFF:
            return local  # confident local result — no need for network search

        cluster_key = self._cluster_key(local.product_name or yolo_class_hint or "unknown")
        memory_entry = await product_memory_service.lookup(cluster_key)
        if product_memory_service.should_skip_global_search(memory_entry):
            return FusedIdentification(
                product_name=memory_entry.product_name,
                fused_score=memory_entry.confidence,
                confidence=_confidence_band(memory_entry.confidence),
                sources=local.sources + ["product_memory"],
                identified=True,
            )

        global_result = await global_product_search_service.search(crop)
        if global_result is None:
            # Network search found nothing better — surface whatever the
            # local pipeline had, even if below the identified floor.
            return local

        fused_score = global_result.confidence
        fused_name = global_result.product_name
        sources = local.sources + [f"global_search:{global_result.source_provider}"]

        await product_memory_service.record_identification(
            cluster_key=cluster_key,
            product_name=fused_name,
            confidence=fused_score,
            source=f"global_search:{global_result.source_provider}",
        )

        return FusedIdentification(
            product_name=fused_name,
            fused_score=fused_score,
            confidence=_confidence_band(fused_score),
            sources=sources,
            identified=fused_score >= _FUSION_FLOOR,
        )

    @staticmethod
    def _cluster_key(product_name: str) -> str:
        return (product_name or "unknown").strip().lower()


product_identification_service = ProductIdentificationService()
