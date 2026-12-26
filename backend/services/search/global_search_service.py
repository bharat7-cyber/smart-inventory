"""
services/search/global_search_service.py
Last-resort identification stage: reverse image search against an external
provider (Google Cloud Vision Web Detection, SerpAPI reverse image search,
Bing Visual Search, etc.) for crops that the 55K catalog FAISS index and
the snapshot-memory index both failed to identify with confidence.

This is DELIBERATELY NEVER called inline from the per-frame detection loop
— network reverse-image-search latency (300ms-3s+) would destroy frame
rate. DetectionService queues a job here via its background executor; the
result lands later (typically via product_memory_service, so the next time
the same product appears it resolves instantly from local memory instead
of hitting the network again).

PRODUCTION SHELL — swap `_call_provider` for a real HTTP client call to
your chosen vision API. Kept provider-agnostic so you can switch vendors
without touching call sites.
"""
import asyncio
from dataclasses import dataclass
from typing import List, Optional

import cv2
import numpy as np

from core.config import settings
from core.logger import logger

try:
    import httpx
    _HTTPX_AVAILABLE = True
except ImportError:
    _HTTPX_AVAILABLE = False


@dataclass
class GlobalSearchResult:
    product_name: str
    confidence: float           # provider-reported confidence, normalized to [0, 1]
    source_provider: str
    source_url: str = ""
    raw_labels: Optional[List[str]] = None


# Floor below which a global search hit is considered too weak to trust as
# an identification (still logged for audit, just not surfaced as a result).
_GLOBAL_SEARCH_CONFIDENCE_FLOOR = 0.45

# Network timeout — this already only runs on the background path, but we
# still want a hard ceiling so one slow request can't pile up the queue.
_REQUEST_TIMEOUT_SECONDS = 8.0


class GlobalSearchService:

    def __init__(self):
        self.provider = getattr(settings, "GLOBAL_SEARCH_PROVIDER", "none")
        self.api_key = getattr(settings, "GLOBAL_SEARCH_API_KEY", None)
        if self.provider == "none" or not self.api_key:
            logger.warning(
                "GlobalSearchService has no provider/API key configured "
                "(settings.GLOBAL_SEARCH_PROVIDER / GLOBAL_SEARCH_API_KEY). "
                "identify() will return no results until configured."
            )

    async def identify(self, crop: np.ndarray) -> Optional[GlobalSearchResult]:
        """
        Async reverse image search. Intended caller: DetectionService's
        background executor, NOT the per-frame hot path.
        """
        if crop is None or crop.size == 0:
            return None
        if self.provider == "none" or not self.api_key:
            return None
        if not _HTTPX_AVAILABLE:
            logger.error("httpx not installed — cannot perform global search. pip install httpx")
            return None

        ok, jpeg_bytes = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            logger.error("Failed to encode crop for global search")
            return None

        try:
            result = await asyncio.wait_for(
                self._call_provider(jpeg_bytes.tobytes()),
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning(f"Global search timed out after {_REQUEST_TIMEOUT_SECONDS}s")
            return None
        except Exception as exc:
            logger.error(f"Global search provider error: {exc}")
            return None

        if result and result.confidence < _GLOBAL_SEARCH_CONFIDENCE_FLOOR:
            logger.debug(
                f"Global search hit '{result.product_name}' "
                f"below confidence floor ({result.confidence:.2f}) — discarding"
            )
            return None

        return result

    async def _call_provider(self, image_bytes: bytes) -> Optional[GlobalSearchResult]:
        """
        Provider dispatch. Implement the real HTTP call for whichever
        vendor you choose; structure below assumes a generic
        "image bytes in, best-label + confidence out" REST API.
        """
        if self.provider == "google_vision":
            return await self._call_google_vision(image_bytes)
        if self.provider == "serpapi":
            return await self._call_serpapi(image_bytes)

        logger.error(f"Unsupported GLOBAL_SEARCH_PROVIDER: '{self.provider}'")
        return None

    async def _call_google_vision(self, image_bytes: bytes) -> Optional[GlobalSearchResult]:
        import base64
        url = f"https://vision.googleapis.com/v1/images:annotate?key={self.api_key}"
        payload = {
            "requests": [{
                "image": {"content": base64.b64encode(image_bytes).decode()},
                "features": [{"type": "WEB_DETECTION"}],
            }]
        }
        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        entities = (
            data.get("responses", [{}])[0]
            .get("webDetection", {})
            .get("webEntities", [])
        )
        if not entities:
            return None

        best = max(entities, key=lambda e: e.get("score", 0.0))
        return GlobalSearchResult(
            product_name=best.get("description", "unknown"),
            confidence=min(1.0, float(best.get("score", 0.0))),
            source_provider="google_vision",
            raw_labels=[e.get("description", "") for e in entities[:5]],
        )

    async def _call_serpapi(self, image_bytes: bytes) -> Optional[GlobalSearchResult]:
        # SerpAPI's reverse image search needs a publicly reachable image
        # URL rather than raw bytes, so a real implementation would first
        # upload the crop to object storage and pass that URL here.
        logger.warning("SerpAPI provider not yet implemented in this shell")
        return None


global_search_service = GlobalSearchService()
global_product_search_service = global_search_service