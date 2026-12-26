"""
services/ai/fallback/global_product_search_service.py

Tier-3 fallback: when both live references (ProductVerificationService) and
the local FAISS catalog (LocalCatalogSearchService) fail to identify a crop,
this service queries external sources to retrieve a matching product image,
embeds it on-the-fly with CLIP, and returns the nearest match.

External sources (tried in order):
  1. Open Food Facts API — barcode-free product image search by name
  2. DuckDuckGo Image Scraper — lightweight, zero-auth fallback
  3. Text-only CLIP zero-shot — last resort when no image can be retrieved

All network I/O is async (httpx).  Results are cached in SQLite to avoid
re-querying on every unknown crop in a session.

Returns a GlobalSearchResult that the ProductIdentificationService can fuse
with LocalCatalogSearchResults.
"""
from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import httpx
import numpy as np

from core.logger import logger
from services.ai.embeddings_manager import embeddings_manager

# ── Constants ─────────────────────────────────────────────────────────────────
# Minimum cosine similarity for a global result to be surfaced
GLOBAL_FLOOR: float = 0.45

# Network timeouts (seconds)
_HTTP_TIMEOUT: float = 4.0

# SQLite cache TTL (seconds) — avoid re-querying for the same name within a day
_CACHE_TTL_SEC: int = 86_400

# Open Food Facts base URL
_OFF_BASE = "https://world.openfoodfacts.org/cgi/search.pl"

# Number of images to fetch & embed from each source before picking best
_MAX_IMAGES_PER_SOURCE: int = 3
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class GlobalSearchResult:
    """Single hit returned from global/external search."""
    product_name: str
    similarity_score: float
    source: str                     # "open_food_facts" | "ddg_images" | "clip_zero_shot"
    image_url: Optional[str] = None
    rank: int = 0
    latency_ms: float = 0.0
    cached: bool = False


@dataclass
class GlobalSearchResponse:
    """Container returned by GlobalProductSearchService.search()."""
    results: List[GlobalSearchResult] = field(default_factory=list)
    best: Optional[GlobalSearchResult] = None
    total_hits: int = 0
    latency_ms: float = 0.0
    query: str = ""

    @property
    def found(self) -> bool:
        return self.best is not None and self.best.similarity_score >= GLOBAL_FLOOR


class GlobalProductSearchService:
    """
    Async external search with SQLite response cache and CLIP re-ranking.

    Usage (inside an async context):
        result = await global_product_search_service.search(crop, "Maggi Noodles")
    """

    def __init__(self, cache_db_path: str = "./global_search_cache.db") -> None:
        self._cache_db = cache_db_path
        self._init_cache_db()
        logger.info("GlobalProductSearchService initialized")

    # ── Public API ────────────────────────────────────────────────────────────

    async def search(
        self,
        crop: np.ndarray,
        product_name_hint: str = "",
        floor: float = GLOBAL_FLOOR,
    ) -> GlobalSearchResponse:
        """
        Search external sources for the best visual match to `crop`.

        Parameters
        ----------
        crop              : BGR numpy array (YOLO crop)
        product_name_hint : best-guess product name from upstream (YOLO class or
                            local catalog partial match); used as search query
        floor             : minimum score to surface a result
        """
        t0 = time.perf_counter()
        query = product_name_hint.strip() or "unknown product"

        # 0. Encode query crop once (shared across all source comparisons)
        crop_embedding = embeddings_manager.encode_image(crop)
        if crop_embedding is None or np.all(crop_embedding == 0):
            logger.warning("GlobalProductSearch: zero crop embedding")
            return GlobalSearchResponse(query=query)

        # 1. Check SQLite cache
        cached = self._cache_get(query)
        if cached:
            result = self._rerank_cached(cached, crop_embedding, floor)
            result.latency_ms = (time.perf_counter() - t0) * 1000.0
            return result

        # 2. Gather candidates from external sources concurrently
        candidate_images: List[Tuple[str, str, str]] = []  # (name, url, source)
        try:
            off_task  = asyncio.create_task(self._search_open_food_facts(query))
            ddg_task  = asyncio.create_task(self._search_ddg_images(query))
            results   = await asyncio.gather(off_task, ddg_task, return_exceptions=True)

            for res in results:
                if isinstance(res, list):
                    candidate_images.extend(res)
        except Exception as exc:
            logger.error(f"GlobalProductSearch gather error: {exc}")

        # 3. Download + embed each candidate image; keep best cosine score
        ranked: List[GlobalSearchResult] = []

        for name, url, source in candidate_images[:_MAX_IMAGES_PER_SOURCE * 2]:
            img_emb = await self._fetch_and_embed(url)
            if img_emb is None:
                continue
            score = float(np.dot(crop_embedding, img_emb))
            ranked.append(GlobalSearchResult(
                product_name=name,
                similarity_score=min(1.0, score),
                source=source,
                image_url=url,
            ))

        # 4. Zero-shot CLIP text as last resort (if no images worked or all below floor)
        best_image_score = max((r.similarity_score for r in ranked), default=0.0)
        if best_image_score < floor and query:
            text_emb = embeddings_manager.encode_text(query)
            if text_emb is not None:
                score = float(np.dot(crop_embedding, text_emb))
                ranked.append(GlobalSearchResult(
                    product_name=query,
                    similarity_score=min(1.0, score),
                    source="clip_zero_shot",
                ))

        ranked.sort(key=lambda r: r.similarity_score, reverse=True)

        # 5. Filter by floor
        filtered = [r for r in ranked if r.similarity_score >= floor]
        for i, r in enumerate(filtered):
            r.rank = i + 1

        best = filtered[0] if filtered else None
        if best:
            logger.info(
                f"GlobalProductSearch: best='{best.product_name}' "
                f"score={best.similarity_score:.4f} source={best.source}"
            )

        response = GlobalSearchResponse(
            results=filtered,
            best=best,
            total_hits=len(filtered),
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            query=query,
        )

        # 6. Cache raw candidates so next call avoids re-downloading
        self._cache_put(query, candidate_images)
        return response

    # ── External Source Adapters ──────────────────────────────────────────────

    async def _search_open_food_facts(
        self, query: str
    ) -> List[Tuple[str, str, str]]:
        """Query Open Food Facts product search API for matching image URLs."""
        candidates: List[Tuple[str, str, str]] = []
        try:
            params = {
                "search_terms": query,
                "search_simple": 1,
                "action": "process",
                "json": 1,
                "page_size": _MAX_IMAGES_PER_SOURCE,
                "fields": "product_name,image_url",
            }
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                r = await client.get(_OFF_BASE, params=params)
                if r.status_code != 200:
                    return candidates
                data = r.json()
                for product in data.get("products", []):
                    name = product.get("product_name", "").strip()
                    url  = product.get("image_url", "").strip()
                    if name and url:
                        candidates.append((name, url, "open_food_facts"))
        except Exception as exc:
            logger.debug(f"Open Food Facts search error: {exc}")
        return candidates

    async def _search_ddg_images(
        self, query: str
    ) -> List[Tuple[str, str, str]]:
        """
        Lightweight DuckDuckGo image search (no API key required).
        Uses the DDG instant-answer image endpoint.
        """
        candidates: List[Tuple[str, str, str]] = []
        try:
            # DDG image search vqd token
            headers = {"User-Agent": "SmartInventoryBot/1.0"}
            search_url = f"https://duckduckgo.com/"
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT, headers=headers) as client:
                # Step 1: get vqd token
                r = await client.post(search_url, data={"q": query})
                vqd = ""
                for line in r.text.split("\n"):
                    if "vqd=" in line:
                        vqd = line.split("vqd=")[1].split("&")[0].strip("'\"")
                        break

                if not vqd:
                    return candidates

                # Step 2: get image results
                img_url = "https://duckduckgo.com/i.js"
                params = {"q": query, "vqd": vqd, "f": ",,,,,", "p": "1", "v7exp": "a"}
                ri = await client.get(img_url, params=params, headers={
                    **headers, "Referer": "https://duckduckgo.com/"
                })
                data = ri.json()
                for result in data.get("results", [])[:_MAX_IMAGES_PER_SOURCE]:
                    title = result.get("title", query).strip()
                    url   = result.get("image", "").strip()
                    if url:
                        candidates.append((title, url, "ddg_images"))
        except Exception as exc:
            logger.debug(f"DDG image search error: {exc}")
        return candidates

    # ── Image download + CLIP embed ───────────────────────────────────────────

    async def _fetch_and_embed(self, url: str) -> Optional[np.ndarray]:
        """Download an image from URL and encode with CLIP. Returns None on failure."""
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                r = await client.get(url)
                if r.status_code != 200 or not r.content:
                    return None

            import io
            import cv2
            from PIL import Image as PILImage

            pil_img = PILImage.open(io.BytesIO(r.content)).convert("RGB")
            img_np  = np.array(pil_img)[:, :, ::-1]   # RGB → BGR for encode_image
            embedding = embeddings_manager.encode_image(img_np)
            return embedding if not np.all(embedding == 0) else None

        except Exception as exc:
            logger.debug(f"Failed to fetch/embed {url}: {exc}")
            return None

    # ── Re-rank from cache ────────────────────────────────────────────────────

    def _rerank_cached(
        self,
        candidates: List[Tuple[str, str, str]],
        crop_embedding: np.ndarray,
        floor: float,
    ) -> GlobalSearchResponse:
        """
        Re-embed cached candidates against the fresh crop embedding.
        (Images change between frames; re-ranking avoids stale scores.)
        """
        # For speed, only rerank text via CLIP (images not re-downloaded from cache)
        results: List[GlobalSearchResult] = []
        for name, url, source in candidates:
            text_emb = embeddings_manager.encode_text(name)
            if text_emb is None:
                continue
            score = float(np.dot(crop_embedding, text_emb))
            results.append(GlobalSearchResult(
                product_name=name,
                similarity_score=min(1.0, score),
                source=source + "_cached",
                image_url=url,
                cached=True,
            ))

        results.sort(key=lambda r: r.similarity_score, reverse=True)
        filtered = [r for r in results if r.similarity_score >= floor]
        for i, r in enumerate(filtered):
            r.rank = i + 1
        best = filtered[0] if filtered else None
        return GlobalSearchResponse(results=filtered, best=best, total_hits=len(filtered))

    # ── SQLite cache ──────────────────────────────────────────────────────────

    def _init_cache_db(self) -> None:
        """Create the cache table if it doesn't exist."""
        try:
            conn = sqlite3.connect(self._cache_db)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS global_search_cache (
                    query_hash TEXT PRIMARY KEY,
                    query_text TEXT NOT NULL,
                    candidates TEXT NOT NULL,   -- JSON array of (name, url, source)
                    created_at REAL NOT NULL
                )
            """)
            conn.commit()
            conn.close()
        except Exception as exc:
            logger.error(f"GlobalProductSearch cache DB init failed: {exc}")

    def _cache_get(
        self, query: str
    ) -> Optional[List[Tuple[str, str, str]]]:
        import json
        key = hashlib.md5(query.lower().encode()).hexdigest()
        try:
            conn = sqlite3.connect(self._cache_db)
            row = conn.execute(
                "SELECT candidates, created_at FROM global_search_cache WHERE query_hash = ?",
                (key,),
            ).fetchone()
            conn.close()
            if row and (time.time() - row[1]) < _CACHE_TTL_SEC:
                return json.loads(row[0])
        except Exception as exc:
            logger.debug(f"Global search cache get error: {exc}")
        return None

    def _cache_put(
        self, query: str, candidates: List[Tuple[str, str, str]]
    ) -> None:
        import json
        key = hashlib.md5(query.lower().encode()).hexdigest()
        try:
            conn = sqlite3.connect(self._cache_db)
            conn.execute(
                """
                INSERT OR REPLACE INTO global_search_cache
                (query_hash, query_text, candidates, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (key, query, json.dumps(candidates), time.time()),
            )
            conn.commit()
            conn.close()
        except Exception as exc:
            logger.debug(f"Global search cache put error: {exc}")

    def get_stats(self) -> dict:
        try:
            conn = sqlite3.connect(self._cache_db)
            count = conn.execute("SELECT COUNT(*) FROM global_search_cache").fetchone()[0]
            conn.close()
            return {"cache_entries": count, "floor": GLOBAL_FLOOR}
        except Exception:
            return {"cache_entries": 0, "floor": GLOBAL_FLOOR}


# ── Singleton ─────────────────────────────────────────────────────────────────
global_product_search_service = GlobalProductSearchService()
