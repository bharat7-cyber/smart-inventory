"""
api/routes/ai_fallback.py

REST endpoints that expose the AI fallback identification pipeline.

Endpoints:
  POST /ai/identify-unknown
    Accepts a crop image upload, runs the full async pipeline
    (local FAISS → global search → fusion), returns the best identification.
    Use from the frontend when a mismatch alert fires and the user wants to
    know "what IS this product?" without re-running a video stream.

  POST /ai/identify-unknown/batch
    Same as above but accepts up to 10 images and returns a list.

  GET  /ai/fallback/stats
    Returns health / stats for each service in the pipeline
    (index size, cache sizes, floors, etc.)

  POST /ai/catalog/rebuild-index
    Triggers a full rebuild of the FAISS catalog index from the DB.
    Protected by JWT auth.  Should be called after bulk product imports.

  POST /ai/catalog/clear-cache
    Clears the local LRU embedding cache in LocalCatalogSearchService.

  DELETE /ai/global-search/cache
    Purges the SQLite response cache in GlobalProductSearchService.
"""
from __future__ import annotations

import io
import time
from typing import List, Optional

import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel

from api.deps import get_current_user
from core.logger import logger
from services.ai.catalog.local_catalog_search_service import local_catalog_search_service
from services.ai.fallback.global_product_search_service import global_product_search_service
from services.ai.fallback.product_identification_service import product_identification_service
from services.ai.embeddings_manager import embeddings_manager

router = APIRouter(prefix="/ai", tags=["AI Fallback Pipeline"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class IdentificationResult(BaseModel):
    product_name: str
    fused_score: float
    confidence: str                   # "high" | "medium" | "low" | "unknown"
    sources: List[str]
    identified: bool
    latency_ms: float


class PipelineStats(BaseModel):
    local_catalog: dict
    global_search: dict
    faiss_index: dict


# ── Helpers ───────────────────────────────────────────────────────────────────

def _upload_to_crop(file_bytes: bytes) -> np.ndarray:
    """Convert raw upload bytes to BGR numpy array."""
    try:
        pil = Image.open(io.BytesIO(file_bytes)).convert("RGB")
        arr = np.array(pil)[:, :, ::-1]    # RGB → BGR
        return arr
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid image: {exc}",
        )


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post(
    "/identify-unknown",
    response_model=IdentificationResult,
    summary="Identify an unknown product crop via the full fallback pipeline",
)
async def identify_unknown(
    file: UploadFile = File(..., description="JPEG/PNG crop of the unrecognised product"),
    product_hint: Optional[str] = None,
    run_global: bool = True,
    _=Depends(get_current_user),
):
    """
    Run the async fallback identification pipeline on a single crop image.

    - **file**: JPEG or PNG crop (bounding-box cutout from live frame)
    - **product_hint**: optional name hint (e.g. YOLO class name) passed to
      global search as the query string
    - **run_global**: if False, skips network requests (local FAISS + snapshot only)
    """
    t0 = time.perf_counter()
    raw = await file.read()
    crop = _upload_to_crop(raw)

    fused = await product_identification_service.identify(
        crop=crop,
        yolo_class_hint=product_hint or "",
        run_global=run_global,
    )

    return IdentificationResult(
        product_name=fused.product_name,
        fused_score=round(fused.fused_score, 4),
        confidence=fused.confidence_level,
        sources=fused.sources,
        identified=fused.identified,
        latency_ms=round((time.perf_counter() - t0) * 1000, 1),
    )


@router.post(
    "/identify-unknown/batch",
    response_model=List[IdentificationResult],
    summary="Batch-identify up to 10 unknown product crops",
)
async def identify_unknown_batch(
    files: List[UploadFile] = File(...),
    product_hint: Optional[str] = None,
    run_global: bool = False,          # default False for batch (network cost)
    _=Depends(get_current_user),
):
    """
    Run the fallback pipeline on up to 10 crop images concurrently.
    Global search is disabled by default for batch to avoid rate-limit issues.
    """
    if len(files) > 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Batch size limit is 10 images.",
        )

    import asyncio

    async def _identify_one(f: UploadFile) -> IdentificationResult:
        t0 = time.perf_counter()
        raw = await f.read()
        crop = _upload_to_crop(raw)
        fused = await product_identification_service.identify(
            crop=crop,
            yolo_class_hint=product_hint or "",
            run_global=run_global,
        )
        return IdentificationResult(
            product_name=fused.product_name,
            fused_score=round(fused.fused_score, 4),
            confidence=fused.confidence_level,
            sources=fused.sources,
            identified=fused.identified,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
        )

    return await asyncio.gather(*[_identify_one(f) for f in files])


@router.get(
    "/fallback/stats",
    response_model=PipelineStats,
    summary="Return health and stats for all fallback pipeline services",
)
async def fallback_stats(_=Depends(get_current_user)):
    """
    Returns diagnostic stats for monitoring dashboards:
    - FAISS catalog index size (should match product count)
    - Local catalog LRU cache utilisation
    - Global search SQLite cache entries
    """
    faiss_stats = embeddings_manager.get_index_stats()
    return PipelineStats(
        local_catalog=local_catalog_search_service.get_stats(),
        global_search=global_product_search_service.get_stats(),
        faiss_index=faiss_stats,
    )


@router.post(
    "/catalog/rebuild-index",
    summary="Rebuild the FAISS catalog index from all product embeddings in the DB",
)
async def rebuild_catalog_index(_=Depends(get_current_user)):
    """
    Triggers a full synchronous rebuild of the FAISS catalog index.
    Call this after bulk-importing products into the `product_catalog` table
    or after running the embedding generation pipeline.

    ⚠ This can take 30-120 seconds for large catalogs. Use the admin panel
    or a background task for production; call this endpoint during off-peak hours.
    """
    try:
        t0 = time.perf_counter()
        success = embeddings_manager.rebuild_catalog_index()
        elapsed = (time.perf_counter() - t0) * 1000.0
        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="rebuild_catalog_index() returned False — check logs for details.",
            )
        # Invalidate the local catalog LRU cache so new embeddings are picked up
        local_catalog_search_service.clear_cache()
        stats = embeddings_manager.get_index_stats()
        return {
            "status": "ok",
            "catalog_index_size": stats["catalog_index_size"],
            "elapsed_ms": round(elapsed, 1),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"rebuild_catalog_index endpoint error: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        )


@router.post(
    "/catalog/clear-cache",
    summary="Clear the local catalog embedding LRU cache",
)
async def clear_catalog_cache(_=Depends(get_current_user)):
    """Clears the in-process LRU cache in LocalCatalogSearchService."""
    local_catalog_search_service.clear_cache()
    return {"status": "ok", "message": "Local catalog LRU cache cleared."}


@router.delete(
    "/global-search/cache",
    summary="Purge the global product search SQLite response cache",
)
async def purge_global_cache(_=Depends(get_current_user)):
    """
    Deletes all entries from the GlobalProductSearchService SQLite cache.
    Useful after catalog updates to force fresh external queries.
    """
    import sqlite3
    try:
        conn = sqlite3.connect(global_product_search_service._cache_db)
        conn.execute("DELETE FROM global_search_cache")
        conn.commit()
        conn.close()
        return {"status": "ok", "message": "Global search cache purged."}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        )
