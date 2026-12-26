"""
services/ai/catalog/local_catalog_search_service.py

Searches the local 55K-product FAISS catalog index for the closest visual match
to a given crop embedding.  This is the PRIMARY fallback tier after the live
reference/barcode check in ProductVerificationService fails.

Architecture position:
    YOLO detect → ProductVerificationService (refs + barcode)
                                ↓ unknown / low confidence
                → LocalCatalogSearchService  (this file, FAISS on 55K products)
                                ↓ still not found (score < floor)
                → GlobalProductSearchService (web / external API)
                                ↓
                → ProductIdentificationService (fuse + rank all results)

Design notes:
  • Reuses the already-loaded EmbeddingsManager's catalog FAISS index and
    _catalog_id_name_map — no duplicate model loading.
  • Adds a per-crop LRU cache keyed on the embedding's first-N bytes so
    identical crops from consecutive frames don't re-query FAISS.
  • Returns a typed CatalogSearchResult list sorted by descending score.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import List, Optional

import numpy as np

from core.logger import logger
from services.ai.embeddings_manager import embeddings_manager, SimilarProduct

# ── Thresholds ────────────────────────────────────────────────────────────────
# Minimum cosine similarity to surface a catalog hit.
# Below this value the result is discarded; GlobalProductSearchService takes over.
LOCAL_CATALOG_FLOOR: float = 0.50

# Top-k hits to pull from FAISS before applying the floor filter.
_FAISS_TOP_K: int = 5

# Simple in-memory LRU for embedding hash → results (avoids re-querying FAISS
# on the same crop across adjacent frames in a stream).
_CACHE_MAX_SIZE: int = 128
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class CatalogSearchResult:
    """Single ranked hit from the local catalog index."""
    product_id: int
    product_name: str
    similarity_score: float        # cosine similarity ∈ [0, 1]
    source: str = "local_catalog"  # constant; used by fusion layer
    rank: int = 0                  # 1-based rank within this result list
    latency_ms: float = 0.0


@dataclass
class LocalCatalogSearchResponse:
    """Container returned by LocalCatalogSearchService.search()."""
    results: List[CatalogSearchResult] = field(default_factory=list)
    best: Optional[CatalogSearchResult] = None
    total_hits: int = 0
    latency_ms: float = 0.0
    index_size: int = 0
    cache_hit: bool = False

    @property
    def found(self) -> bool:
        return self.best is not None and self.best.similarity_score >= LOCAL_CATALOG_FLOOR


def _embedding_hash(emb: np.ndarray) -> str:
    """Fast stable hash for a float32 embedding array (used as cache key)."""
    return hashlib.md5(emb.tobytes()).hexdigest()


class LocalCatalogSearchService:
    """
    Wraps the catalog FAISS index (managed by EmbeddingsManager) with:
      - crop → embedding encoding
      - threshold filtering
      - per-result name resolution via EmbeddingsManager._catalog_id_name_map
      - simple LRU response cache keyed on embedding hash
    """

    def __init__(self) -> None:
        # Simple dict-based LRU (avoid extra dependency)
        self._cache: dict[str, LocalCatalogSearchResponse] = {}
        self._cache_order: list[str] = []
        logger.info("LocalCatalogSearchService initialized")

    # ── Public API ────────────────────────────────────────────────────────────

    def search_by_crop(
        self,
        crop: np.ndarray,
        top_k: int = _FAISS_TOP_K,
        floor: float = LOCAL_CATALOG_FLOOR,
    ) -> LocalCatalogSearchResponse:
        """
        Encode crop → CLIP embedding → FAISS search → filtered CatalogSearchResult list.

        Parameters
        ----------
        crop  : BGR numpy array from YOLO bounding box
        top_k : number of candidates to pull from FAISS before floor filtering
        floor : minimum cosine similarity to include in results

        Returns
        -------
        LocalCatalogSearchResponse — always safe to consume; .found is False
        if nothing above floor was returned.
        """
        t0 = time.perf_counter()

        if crop is None or crop.size == 0:
            return LocalCatalogSearchResponse()

        # 1. Encode
        embedding = embeddings_manager.encode_image(crop)
        if embedding is None or np.all(embedding == 0):
            logger.warning("LocalCatalogSearch: zero embedding returned for crop")
            return LocalCatalogSearchResponse()

        # 2. Cache lookup
        cache_key = _embedding_hash(embedding)
        cached = self._cache_get(cache_key)
        if cached is not None:
            cached.cache_hit = True
            return cached

        # 3. FAISS search via EmbeddingsManager
        response = self.search_by_embedding(embedding, top_k=top_k, floor=floor)
        response.latency_ms = (time.perf_counter() - t0) * 1000.0

        # 4. Cache store
        self._cache_put(cache_key, response)
        return response

    def search_by_embedding(
        self,
        embedding: np.ndarray,
        top_k: int = _FAISS_TOP_K,
        floor: float = LOCAL_CATALOG_FLOOR,
    ) -> LocalCatalogSearchResponse:
        """
        Direct embedding → FAISS search (skips CLIP encoding step).
        Useful when the caller already has an embedding (e.g. from a shared
        encoding step earlier in the pipeline).
        """
        t0 = time.perf_counter()

        try:
            idx = embeddings_manager.catalog_index
            if idx is None or idx.ntotal == 0:
                logger.warning(
                    "LocalCatalogSearch: catalog FAISS index is empty or not loaded. "
                    "Run embeddings_manager.rebuild_catalog_index() first."
                )
                return LocalCatalogSearchResponse()

            index_size = idx.ntotal

            # FAISS inner-product search (vectors are L2-normalized → == cosine)
            query = embedding.reshape(1, -1).astype(np.float32)
            k_actual = min(top_k, idx.ntotal)
            distances, indices = idx.search(query, k_actual)

            raw: List[SimilarProduct] = []
            for faiss_idx, dist in zip(indices[0], distances[0]):
                if faiss_idx < 0:
                    continue
                pid = int(embeddings_manager.catalog_id_map[faiss_idx])
                name = embeddings_manager._catalog_id_name_map.get(pid, f"product_{pid}")
                raw.append(SimilarProduct(
                    product_id=pid,
                    product_name=name,
                    similarity_score=min(1.0, float(dist)),
                    distance=float(dist),
                ))

            # Filter by floor and build typed results
            filtered = [r for r in raw if r.similarity_score >= floor]
            filtered.sort(key=lambda r: r.similarity_score, reverse=True)

            catalog_results = [
                CatalogSearchResult(
                    product_id=r.product_id,
                    product_name=r.product_name,
                    similarity_score=r.similarity_score,
                    rank=rank + 1,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                )
                for rank, r in enumerate(filtered)
            ]

            best = catalog_results[0] if catalog_results else None

            if best:
                logger.info(
                    f"LocalCatalogSearch: top match '{best.product_name}' "
                    f"(score={best.similarity_score:.4f}, index_size={index_size})"
                )
            else:
                logger.debug(
                    f"LocalCatalogSearch: no match above floor={floor:.2f} "
                    f"(best raw score={raw[0].similarity_score:.4f if raw else 0.0:.4f})"
                )

            return LocalCatalogSearchResponse(
                results=catalog_results,
                best=best,
                total_hits=len(catalog_results),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                index_size=index_size,
            )

        except Exception as exc:
            logger.error(f"LocalCatalogSearch FAISS error: {exc}", exc_info=True)
            return LocalCatalogSearchResponse()

    def get_stats(self) -> dict:
        """Return diagnostic stats for the /ai/fallback/stats API endpoint."""
        idx = embeddings_manager.catalog_index
        return {
            "index_loaded": idx is not None,
            "index_size": idx.ntotal if idx else 0,
            "cache_size": len(self._cache),
            "floor": LOCAL_CATALOG_FLOOR,
        }

    # ── Cache helpers ─────────────────────────────────────────────────────────

    def _cache_get(self, key: str) -> Optional[LocalCatalogSearchResponse]:
        if key in self._cache:
            # Move to most-recently-used end
            self._cache_order.remove(key)
            self._cache_order.append(key)
            return self._cache[key]
        return None

    def _cache_put(self, key: str, value: LocalCatalogSearchResponse) -> None:
        if key in self._cache:
            self._cache_order.remove(key)
        self._cache[key] = value
        self._cache_order.append(key)
        # Evict LRU entry when over capacity
        while len(self._cache_order) > _CACHE_MAX_SIZE:
            oldest = self._cache_order.pop(0)
            self._cache.pop(oldest, None)

    def clear_cache(self) -> None:
        self._cache.clear()
        self._cache_order.clear()


# ── Singleton ─────────────────────────────────────────────────────────────────
local_catalog_search_service = LocalCatalogSearchService()
