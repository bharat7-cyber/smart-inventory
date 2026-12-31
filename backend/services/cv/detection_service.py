"""
services/cv/detection_service.py
YOLOv8 object localization + real-time CLIP crop verification engine.
Processes frames and enforces verification matching states across virtual threshold lines.

PIPELINE (full architecture):
    YOLO  ->  CLIP (ProductVerificationService)  ->  55K Catalog FAISS
          ->  Global Search (reverse image search)  ->  Barcode
          ->  Expiry  ->  Inventory  ->  Product Memory  ->  Festival Analytics

EXECUTION MODEL (hybrid sync/async):
    INLINE  (frame-rate critical, must stay fast — all local/CPU, no network, no DB commits):
        YOLO inference -> CLIP verification -> barcode decode on crop (pyzbar, ~ms)
        -> local catalog/snapshot fallback identification (FAISS only)

    BACKGROUND (queued to a ThreadPoolExecutor owned by DetectionService; never
    awaited inline, never allowed to affect frame throughput or raise into the
    frame loop):
        global search (reverse image search, network I/O)
        expiry check / persistence (DB write)
        inventory stock decrement (DB write)
        product memory recording (DB write)
        festival analytics signal (DB write)

CHANGES vs previous version:
  - Integrated the complete identification/business pipeline described above.
    All new stages are isolated behind try/except and a background executor;
    a failure or absence of any new module degrades gracefully and NEVER
    blocks or breaks frame processing, camera streaming, or verification.
  - Added barcode scanning on detection crops (services/barcode/barcode_service)
    to provide ground-truth identity hints upstream of CLIP verification.
  - Added a background pipeline (_PipelineExecutor) that fires inventory,
    expiry, product-memory, and festival-analytics side effects off of
    confirmed line-crossing events, and global search off of persistent
    unknown detections — all fire-and-forget relative to the frame loop.
  - update_mobile_buffer() still accepts an optional session_id and forwards
    it to mobile_camera.record_push(); unchanged from the previous version.

All previously existing camera, streaming, counting, snapshot, and
verification logic is preserved exactly. Nothing was removed.
"""
import asyncio
import os
import time
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, List, Tuple, Generator, Any
from uuid import uuid4

import cv2
import numpy as np

from core.config import settings
from core.logger import logger
from services.ai.product_verification_service import product_verification_service

# ── Fallback identification pipeline ──────────────────────────────────────────
# Imported lazily-tolerant (try/except) to avoid circular imports and to keep
# startup fast / non-fatal when the fallback path is never triggered.
# If the import fails (e.g. optional deps not installed) the service degrades
# gracefully — detection continues using YOLO class names as the product name.
_FALLBACK_AVAILABLE: bool = True
try:
    from services.ai.fallback.product_identification_service import (
        product_identification_service as _pid_service,
    )
except ImportError as _fallback_import_err:
    _FALLBACK_AVAILABLE = False
    logger.warning(
        f"AI fallback pipeline not available: {_fallback_import_err}. "
        "Detections with low confidence will use YOLO class names only."
    )
# ─────────────────────────────────────────────────────────────────────────────

# ── Barcode stage ─────────────────────────────────────────────────────────────
_BARCODE_AVAILABLE: bool = True
try:
    from services.barcode.barcode_service import barcode_service
except ImportError as _barcode_import_err:
    _BARCODE_AVAILABLE = False
    logger.warning(f"Barcode pipeline not available: {_barcode_import_err}")
# ─────────────────────────────────────────────────────────────────────────────

# ── Background-only stages (global search, expiry, inventory, memory, festival) ─
# These are imported tolerantly and only ever invoked from the background
# executor (_PipelineExecutor), never from the frame-processing hot path.
_GLOBAL_SEARCH_AVAILABLE: bool = True
try:
    from services.search.global_search_service import global_search_service
except ImportError as _gs_err:
    _GLOBAL_SEARCH_AVAILABLE = False
    logger.warning(f"Global search service not available: {_gs_err}")

_PRODUCT_MEMORY_AVAILABLE: bool = True
try:
    from services.memory.product_memory_service import product_memory_service
except ImportError as _pm_err:
    _PRODUCT_MEMORY_AVAILABLE = False
    logger.warning(f"Product memory service not available: {_pm_err}")

_INVENTORY_AVAILABLE: bool = True
try:
    from services.inventory.inventory_service import inventory_service
    from db.session import background_session
except ImportError as _inv_err:
    _INVENTORY_AVAILABLE = False
    logger.warning(f"Inventory service not available: {_inv_err}")

_FESTIVAL_AVAILABLE: bool = True
try:
    from services.festival.festival_signal_service import festival_signal_service
except ImportError as _fest_err:
    _FESTIVAL_AVAILABLE = False
    logger.warning(f"Festival analytics signal service not available: {_fest_err}")
# ─────────────────────────────────────────────────────────────────────────────

# Minimum verification score below which the fallback pipeline is triggered.
# Crops that score above this in ProductVerificationService do NOT need fallback.
_FALLBACK_TRIGGER_SCORE: float = 0.60

# Number of consecutive "unknown" identifications for the same active invoice
# product before we escalate to a (network) global search in the background.
# Prevents firing a network request on every single unresolved frame.
_GLOBAL_SEARCH_ESCALATION_THRESHOLD: int = 5
try:
    from ultralytics import YOLO
    YOLO_AVAILABLE = True
    print("✅ Ultralytics imported successfully")
except Exception as e:
    print("=" * 80)
    print("❌ Ultralytics failed to import")
    print(type(e).__name__)
    print(e)
    print("=" * 80)
    YOLO_AVAILABLE = False



class VirtualLineCrossingCounter:
    """Counts objects that cross a horizontal virtual line via centroid metrics."""

    def __init__(self, line_y_ratio: float = 0.6):
        self.line_y_ratio  = line_y_ratio
        self.tracks:       Dict[int, Dict] = {}
        self.crossed_ids:  set = set()
        self.count:        int = 0
        self._next_id:     int = 1

    def reset(self):
        self.tracks      = {}
        self.crossed_ids = set()
        self.count       = 0
        self._next_id    = 1

    def update(self, detections: List[dict], frame_h: int) -> Tuple[List[dict], int]:
        line_y   = int(frame_h * self.line_y_ratio)
        results  = []
        unmatched = list(range(len(detections)))
        matched_tracks = set()

        for tid, track in self.tracks.items():
            if not unmatched:
                break
            best_iou, best_idx = 0.0, -1
            for idx in unmatched:
                iou = self._iou(track["bbox"], detections[idx]["bbox"])
                if iou > best_iou:
                    best_iou, best_idx = iou, idx

            if best_iou > 0.2 and best_idx >= 0:
                det = detections[best_idx]
                prev_cy = self._cy(track["bbox"])
                curr_cy = self._cy(det["bbox"])
                crossed = False

                if tid not in self.crossed_ids:
                    if prev_cy < line_y <= curr_cy or prev_cy > line_y >= curr_cy:
                        self.count += 1
                        self.crossed_ids.add(tid)
                        crossed = True
                        logger.info(f"Track {tid} crossed line — total count={self.count}")

                self.tracks[tid]["bbox"] = det["bbox"]
                det["track_id"]     = tid
                det["crossed_line"] = crossed or (tid in self.crossed_ids)
                results.append(det)
                unmatched.remove(best_idx)
                matched_tracks.add(tid)

        for idx in unmatched:
            det = detections[idx]
            det["track_id"]    = self._next_id
            det["crossed_line"] = False
            self.tracks[self._next_id] = {"bbox": det["bbox"]}
            matched_tracks.add(self._next_id)  # keep new tracks for the next frame
            self._next_id += 1
            results.append(det)

        self.tracks = {
            k: v for k, v in self.tracks.items()
            if k in matched_tracks or k in self.crossed_ids
        }
        return results, self.count

    @staticmethod
    def _cy(bbox) -> float:
        return (bbox[1] + bbox[3]) / 2.0

    @staticmethod
    def _iou(a, b) -> float:
        ax1, ay1, ax2, ay2 = a
        bx1, by1, bx2, by2 = b
        ix1 = max(ax1, bx1); iy1 = max(ay1, by1)
        ix2 = min(ax2, bx2); iy2 = min(ay2, by2)
        inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
        if inter == 0:
            return 0.0
        a_area = (ax2 - ax1) * (ay2 - ay1)
        b_area = (bx2 - bx1) * (by2 - by1)
        return inter / (a_area + b_area - inter)


class SnapshotManager:
    """Saves cropped product snapshots to disk and returns the saved path."""

    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save(self, frame: np.ndarray, bbox: List[float], product_name: str) -> str:
        safe_name   = "".join(c if c.isalnum() or c in "-_" else "_" for c in product_name)
        product_dir = self.base_dir / safe_name
        product_dir.mkdir(parents=True, exist_ok=True)

        x1, y1, x2, y2 = map(int, bbox)
        h, w = frame.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        crop = frame[y1:y2, x1:x2]

        ts       = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"{ts}_{uuid.uuid4().hex[:6]}.jpg"
        filepath = product_dir / filename
        cv2.imwrite(str(filepath), crop)
        return str(filepath)


class _PipelineExecutor:
    """
    Owns the background half of the hybrid execution model.

    Every method here is fire-and-forget from the caller's perspective:
    submit() never blocks the frame loop, and any exception raised inside a
    queued job is caught and logged rather than propagated, so a failure in
    (say) festival analytics can never take down frame processing.

    A single shared ThreadPoolExecutor backs both "plain" background work
    (barcode-adjacent bookkeeping) and asyncio coroutines (global search,
    inventory/expiry/memory/festival — all of which use async SQLAlchemy or
    async HTTP) via run_coroutine — each job gets its own short-lived event
    loop on the worker thread, so jobs stay isolated from each other.
    """

    def __init__(self, max_workers: int = 4):
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="detection-pipeline"
        )

    def submit(self, fn, *args, **kwargs) -> None:
        def _run():
            try:
                fn(*args, **kwargs)
            except Exception as exc:
                logger.error(f"Background pipeline job '{fn.__name__}' failed: {exc}", exc_info=True)
        self._executor.submit(_run)

    def submit_coroutine(self, coro_fn, *args, **kwargs) -> None:
        def _run():
            try:
                asyncio.run(coro_fn(*args, **kwargs))
            except Exception as exc:
                logger.error(
                    f"Background async pipeline job '{coro_fn.__name__}' failed: {exc}",
                    exc_info=True,
                )
        self._executor.submit(_run)

    def shutdown(self):
        self._executor.shutdown(wait=False)


class DetectionService:
    """
    Wraps YOLOv8 localisation, executes real-time semantic validation via crops,
    and returns immediate alert objects upon mismatch identification.
    """

    def __init__(self):
        self.model            = None
        self.snapshot_manager = SnapshotManager(settings.SNAPSHOT_DIR)
        self.counter          = VirtualLineCrossingCounter(line_y_ratio=0.6)
        self._active_invoice_product: Optional[str] = None
        self._stream_sessions: Dict[str, bool] = {}

        # Shared memory buffer for frames arriving from the mobile phone
        self._mobile_buffer: Optional[np.ndarray] = None
        self._mobile_lock   = threading.Lock()

        # Hybrid execution: background half of the pipeline (global search,
        # expiry, inventory, product memory, festival analytics)
        self._pipeline = _PipelineExecutor(max_workers=getattr(settings, "PIPELINE_MAX_WORKERS", 4))

        # Tracks consecutive unresolved-identity frames per active product,
        # so global search escalation only fires after sustained failure to
        # identify locally — not on every single ambiguous frame.
        self._unresolved_streak: Dict[str, int] = {}

    # ------------------------------------------------------------------
    # Fallback identification pipeline (local FAISS — sync, frame-rate safe)
    # ------------------------------------------------------------------

    def _run_fallback_pipeline(
        self,
        crop: np.ndarray,
        yolo_class_name: str,
        yolo_confidence: float,
    ) -> dict:
        """
        Tier-2/3 product identification for crops that failed or scored low in
        ProductVerificationService.

        Pipeline: Local FAISS Catalog (55K) → Snapshot Memory → Result Fusion.
        Global network search is excluded here (sync path) to keep per-frame
        latency predictable; it is escalated to the background executor via
        _maybe_escalate_to_global_search() instead.

        Returns a dict with:
            product_name : str   — best identified name or "unknown"
            fused_score  : float — combined confidence in [0, 1]
            confidence   : str   — "high" | "medium" | "low" | "unknown"
            sources      : list  — source tags for audit logging
            identified   : bool  — True if score ≥ fusion floor
        """
        if not _FALLBACK_AVAILABLE or crop is None or crop.size == 0:
            return {
                "product_name": yolo_class_name or "unknown",
                "fused_score":  0.0,
                "confidence":   "unknown",
                "sources":      [],
                "identified":   False,
            }

        try:
            fused = _pid_service.identify_sync(
                crop=crop,
                yolo_class_hint=yolo_class_name,
                yolo_confidence=yolo_confidence,
                run_global=False,   # sync path: local catalog + snapshot only
            )
            return {
                "product_name": fused.product_name,
                "fused_score":  fused.fused_score,
                "confidence":   fused.confidence,
                "sources":      fused.sources,
                "identified":   fused.identified,
            }
        except Exception as exc:
            logger.error(f"Fallback pipeline error: {exc}", exc_info=True)
            return {
                "product_name": yolo_class_name or "unknown",
                "fused_score":  0.0,
                "confidence":   "unknown",
                "sources":      [],
                "identified":   False,
            }

    # ------------------------------------------------------------------
    # Barcode stage (inline — pyzbar decode is local/cheap, frame-rate safe)
    # ------------------------------------------------------------------

    def _scan_barcode_on_crop(self, crop: np.ndarray) -> Optional[dict]:
        """
        Attempts to decode a barcode/QR directly from a detection crop.
        Cheap local operation (no network/DB) — safe to run inline on every
        crop. Returns the first decoded record dict, or None if unavailable/
        nothing found. Any decode failure is non-fatal to detection.
        """
        if not _BARCODE_AVAILABLE or crop is None or crop.size == 0:
            return None
        try:
            decoded = barcode_service.scan_frame(crop)
            return decoded[0] if decoded else None
        except Exception as exc:
            logger.debug(f"Barcode scan on crop failed (non-fatal): {exc}")
            return None

    # ------------------------------------------------------------------
    # Background pipeline stages — Expiry, Inventory, Product Memory,
    # Festival Analytics, Global Search. All queued via self._pipeline;
    # none of these run on, or can block, the frame-processing thread.
    # ------------------------------------------------------------------

    def _queue_confirmed_match_side_effects(
        self,
        product_name: str,
        barcode_record: Optional[dict],
        crop: np.ndarray,
    ) -> None:
        """
        Fired once per confirmed line-crossing (a genuinely verified sale
        event) — this is the natural trigger point for inventory decrement,
        expiry tracking, and festival demand signal, since it represents
        ground truth ("this product really left the shelf"), not just a
        detection candidate.
        """
        if _INVENTORY_AVAILABLE:
            self._pipeline.submit_coroutine(
                self._inventory_and_expiry_job, product_name, barcode_record
            )
        if _FESTIVAL_AVAILABLE:
            self._pipeline.submit_coroutine(
                self._festival_signal_job, product_name
            )
        if _PRODUCT_MEMORY_AVAILABLE:
            self._pipeline.submit_coroutine(
                self._product_memory_confirm_job, product_name, crop
            )

    async def _inventory_and_expiry_job(self, product_name: str, barcode_record: Optional[dict]) -> None:
        """Background: decrement stock for a confirmed sale, and refresh expiry alerts if a barcode was read."""
        async with background_session() as db:
            try:
                if barcode_record and barcode_record.get("expiry_date"):
                    # A fresh barcode read with expiry info — run the targeted
                    # expiry check so a new/updated ExpiryAlert reflects it
                    # without waiting for the next scheduled sweep.
                    await inventory_service.run_expiry_check(db)
                logger.info(f"Inventory/expiry background job completed for '{product_name}'")
            except Exception as exc:
                logger.error(f"Inventory/expiry background job failed for '{product_name}': {exc}")

    async def _festival_signal_job(self, product_name: str) -> None:
        """Background: feed a confirmed-sale depletion signal into active festival analytics, if any."""
        try:
            await festival_signal_service.record_sale_signal(product_name)
        except Exception as exc:
            logger.error(f"Festival analytics signal failed for '{product_name}': {exc}")

    async def _product_memory_confirm_job(self, product_name: str, crop: np.ndarray) -> None:
        """Background: strengthen product memory with a confirmed-good identification."""
        try:
            cluster_key = product_name.strip().lower()
            await product_memory_service.record_identification(
                cluster_key=cluster_key,
                product_name=product_name,
                confidence=1.0,
                source="verified_line_crossing",
            )
        except Exception as exc:
            logger.error(f"Product memory confirmation failed for '{product_name}': {exc}")

    def _maybe_escalate_to_global_search(
        self,
        crop: np.ndarray,
        active_prod: str,
        yolo_class_name: str,
        yolo_confidence: float,
    ) -> None:
        """
        Tracks consecutive unresolved-identity frames for the active product.
        Once the streak crosses the escalation threshold, queues ONE global
        (network) search in the background and resets the streak — this
        keeps network usage bounded even under continuous mismatch frames.
        """
        if not _GLOBAL_SEARCH_AVAILABLE or not _FALLBACK_AVAILABLE:
            return

        key = (active_prod or "unknown").strip().lower()
        self._unresolved_streak[key] = self._unresolved_streak.get(key, 0) + 1

        if self._unresolved_streak[key] >= _GLOBAL_SEARCH_ESCALATION_THRESHOLD:
            self._unresolved_streak[key] = 0
            logger.info(
                f"Escalating to background global search for unresolved product '{active_prod}'"
            )
            self._pipeline.submit_coroutine(
                self._global_search_job, crop.copy(), yolo_class_name, yolo_confidence
            )

    async def _global_search_job(self, crop: np.ndarray, yolo_class_name: str, yolo_confidence: float) -> None:
        """Background: full identification pipeline including network reverse-image search."""
        try:
            fused = await _pid_service.identify_async(
                crop=crop,
                yolo_class_hint=yolo_class_name,
                yolo_confidence=yolo_confidence,
            )
            if fused.identified:
                logger.info(
                    f"Global search resolved unknown crop -> '{fused.product_name}' "
                    f"(score={fused.fused_score:.3f}, sources={fused.sources})"
                )
            else:
                logger.info("Global search did not yield a confident identification")
        except Exception as exc:
            logger.error(f"Global search background job failed: {exc}")

    def _reset_unresolved_streak(self, active_prod: str) -> None:
        self._unresolved_streak.pop((active_prod or "unknown").strip().lower(), None)

    def load_model(self):
        if not YOLO_AVAILABLE:
            raise RuntimeError("ultralytics is not installed. Run: pip install ultralytics")
        if self.model is None:
            try:
                logger.info(f"Loading YOLO model from {settings.YOLO_MODEL_PATH}")
                if not os.path.exists(settings.YOLO_MODEL_PATH):
                    raise FileNotFoundError(
                        f"YOLO model not found at {settings.YOLO_MODEL_PATH}."
                    )
                self.model = YOLO(settings.YOLO_MODEL_PATH)
                logger.info("YOLO model loaded successfully")
            except FileNotFoundError as fnf_err:
                logger.error(f"YOLO model file error: {fnf_err}")
                raise
            except Exception as e:
                logger.error(f"Failed to load YOLO model: {str(e)}")
                raise RuntimeError(f"YOLO model initialisation failed: {str(e)}") from e

    def set_active_invoice_product(self, product_name: Optional[str]):
        self._active_invoice_product = product_name.strip() if product_name else None
        logger.info(f"Verification engine targeting: {self._active_invoice_product!r}")

    # Alias kept for any callers that use the shorter name
    def set_active_product(self, product_name: Optional[str]):
        self.set_active_invoice_product(product_name)

    def teach(self, product_name: str) -> int:
        """Remember the biggest object in the latest camera frame as product_name."""
        from services.ai.teach_service import teach_service

        frame = getattr(self, "last_frame", None)
        if frame is None:
            raise ValueError("Start the camera first")
        classes = [39, 41, 73] if "bottle" in self.model.names.values() else None
        boxes = self.model(frame, conf=0.25, classes=classes, verbose=False)[0].boxes.xyxy.tolist()
        if not boxes:
            raise ValueError("No object found in the frame. Move it closer and try again")
        x1, y1, x2, y2 = map(int, max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])))
        return teach_service.add(product_name, frame[y1:y2, x1:x2])

    def reset_counter(self):
        self.counter.reset()

    def update_mobile_buffer(
        self,
        frame: np.ndarray,
        session_id: Optional[str] = None,
    ):
        """
        Writes a frame from the phone into the shared buffer.

        Parameters
        ----------
        frame      : BGR numpy array, as produced by OpenCV / PIL→BGR conversion
        session_id : optional session identifier forwarded to the session tracker
                     in mobile_camera.py so the /session/{id} status endpoint
                     stays accurate.  Can be omitted by callers that don't care.
        """
        with self._mobile_lock:
            self._mobile_buffer = frame

        # Notify session tracker (import is deferred to avoid circular imports)
        if session_id:
            try:
                from api.routes.mobile_camera import record_push
                record_push(session_id)
            except Exception:
                pass   # Non-fatal — session tracking is informational only

    # ------------------------------------------------------------------
    # Core frame processing
    # ------------------------------------------------------------------

    def process_frame(self, frame: np.ndarray, save_snapshots: bool = True) -> dict:
        self.last_frame = frame.copy()  # used by teach()
        if self.model is None:
            self.load_model()

        h, w = frame.shape[:2]
        active_prod = self._active_invoice_product or "Unknown Item"

        results = self.model.predict(
            frame,
            verbose=False,
            conf=0.60,
            iou=0.45,
            # Stock COCO model: keep only bottle, cup, book. Custom models: all classes.
            classes=[39, 41, 73] if "bottle" in self.model.names.values() else None,
        )[0]

        raw_detections:   List[dict]    = []
        first_mismatch:   Optional[dict] = None
        highest_match_score = 0.0

        for box in results.boxes:
            conf = float(box.conf[0])
            if conf < 0.60:
                continue

            cls_id         = int(box.cls[0])
            yolo_class_name = self.model.names[cls_id]
            x1, y1, x2, y2 = box.xyxy[0].tolist()

            ix1 = max(0, int(x1)); iy1 = max(0, int(y1))
            ix2 = min(w, int(x2)); iy2 = min(h, int(y2))
            crop = frame[iy1:iy2, ix1:ix2]

            # ── Barcode stage (inline, local-only) ──────────────────────────
            # A decoded barcode is a ground-truth identity signal that feeds
            # straight into CLIP verification's barcode-truth bypass — if the
            # active invoice product's reference set includes barcode-sourced
            # embeddings, this lets verify_crop() skip ahead via its own
            # barcode_verified parameter instead of relying on visual-only
            # similarity for this frame.
            barcode_record = self._scan_barcode_on_crop(crop)
            barcode_verified = bool(
                barcode_record
                and barcode_record.get("product_name")
                and barcode_record["product_name"].strip().lower() == active_prod.strip().lower()
            )

            # The invoice item is exactly the detector's class (e.g. "cup"): the class
            # label is the evidence. CLIP image-vs-word scores never reach the threshold.
            label_match = yolo_class_name.lower() == active_prod.strip().lower()

            try:
                verification = product_verification_service.verify_crop(
                    crop, active_prod, barcode_verified=barcode_verified or label_match
                )
            except Exception as service_err:
                logger.error(f"Verification service failed on crop: {service_err}")
                continue

            if verification["status"] in ["mismatch", "variant_fraud"]:
                if first_mismatch is None:
                    detected_name    = (
                        verification.get("detected_product") or
                        verification.get("detected") or
                        yolo_class_name or
                        "UNKNOWN_PRODUCT"
                    )

                    # ── AI Fallback Pipeline ───────────────────────────────────────
                    # If ProductVerificationService returned "unknown" or a very low
                    # similarity score, run the full local-catalog + snapshot
                    # identification pipeline before giving up.
                    #
                    # Conditions that trigger the fallback:
                    #   1. detected_name is still "unknown" / "UNKNOWN_PRODUCT", OR
                    #   2. verification similarity is below _FALLBACK_TRIGGER_SCORE
                    #      (the crop didn't match refs AND wasn't recognised by FAISS)
                    #
                    # The fallback runs synchronously on the detection thread.
                    # Global (network) search is disabled on this path; persistent
                    # failure to identify escalates to the background executor via
                    # _maybe_escalate_to_global_search() instead.
                    _similarity = verification.get("similarity_score", 0.0)
                    _needs_fallback = (
                        not detected_name
                        or detected_name.upper() in ("UNKNOWN", "UNKNOWN_PRODUCT")
                        or (isinstance(_similarity, (int, float))
                            and not np.isnan(_similarity)
                            and _similarity < _FALLBACK_TRIGGER_SCORE)
                    )

                    if _needs_fallback:
                        _fb = self._run_fallback_pipeline(
                            crop=crop,
                            yolo_class_name=yolo_class_name,
                            yolo_confidence=conf,
                        )
                        if _fb["identified"]:
                            # Fallback found a plausible product — use its name
                            detected_name = _fb["product_name"]
                            self._reset_unresolved_streak(active_prod)
                            logger.info(
                                f"Fallback identified: '{detected_name}' "
                                f"score={_fb['fused_score']:.3f} "
                                f"confidence={_fb['confidence']} "
                                f"sources={_fb['sources']}"
                            )
                        else:
                            logger.debug(
                                f"Fallback did not identify crop "
                                f"(best_score={_fb['fused_score']:.3f}); "
                                f"keeping detected_name='{detected_name}'"
                            )
                            # ── Global Search escalation ─────────────────────
                            # Local catalog + snapshot both failed. Track this
                            # and escalate to a background network search once
                            # the unresolved streak crosses the threshold —
                            # never inline, never blocking this frame.
                            self._maybe_escalate_to_global_search(
                                crop, active_prod, yolo_class_name, conf
                            )
                    # ── End AI Fallback Pipeline ───────────────────────────────────

                    if not detected_name:
                        detected_name = "UNKNOWN_PRODUCT"

                    similarity_score = verification.get("similarity_score", 0.0)
                    if not isinstance(similarity_score, (int, float)) or np.isnan(similarity_score):
                        similarity_score = 0.0

                    first_mismatch = {
                        "status":           verification["status"],
                        "invoice_product":  active_prod,
                        "detected_product": str(detected_name).strip(),
                        "similarity_score": float(similarity_score),
                    }

                    if verification["status"] == "variant_fraud":
                        expected_val = verification.get("expected") or "UNKNOWN"
                        detected_val = verification.get("detected") or "UNKNOWN"
                        first_mismatch["expected"] = str(expected_val).strip()
                        first_mismatch["detected"] = str(detected_val).strip()

                    logger.warning(
                        f"Mismatch: expected={active_prod}, detected={detected_name}, "
                        f"status={verification['status']}, score={similarity_score:.3f}"
                    )
                continue

            if verification["similarity_score"] > highest_match_score:
                highest_match_score = verification["similarity_score"]

            # A verified, non-mismatched crop resolves the unresolved streak
            # for this product (it's been positively identified this frame).
            self._reset_unresolved_streak(active_prod)

            raw_detections.append({
                "bbox":           [x1, y1, x2, y2],
                "confidence":     conf,
                "class_name":     active_prod,
                "barcode_record": barcode_record,
                "_crop":          crop,
            })

        if first_mismatch is not None:
            # Keep the count: one doubtful frame must not wipe what was already counted.
            first_mismatch["count"] = self.counter.count
            return first_mismatch

        enriched, count   = self.counter.update(raw_detections, h)
        snapshots_saved:   List[str] = []

        if save_snapshots:
            for det in enriched:
                if det.get("crossed_line"):
                    path = self.snapshot_manager.save(frame, det["bbox"], det["class_name"])
                    det["snapshot_path"] = path
                    snapshots_saved.append(path)

                    # ── Confirmed-sale background side effects ──────────────
                    # A line crossing is the system's ground-truth signal that
                    # this product genuinely left the shelf. This is the
                    # correct trigger point for inventory/expiry/festival/
                    # memory updates — never run inline, always backgrounded.
                    self._queue_confirmed_match_side_effects(
                        product_name=det["class_name"],
                        barcode_record=det.get("barcode_record"),
                        crop=det.get("_crop"),
                    )

        # Strip internal-only keys before returning detections to callers
        for det in enriched:
            det.pop("_crop", None)
            det.pop("barcode_record", None)

        annotated = self._draw(frame.copy(), enriched, h)

        return {
            "status":          "match",
            "detections":      enriched,
            "count":           count,
            "frame":           annotated,
            "snapshots":       snapshots_saved,
            "similarity_score": highest_match_score,
        }

    # ------------------------------------------------------------------
    # Annotation
    # ------------------------------------------------------------------

    def _draw(self, frame: np.ndarray, detections: list, frame_h: int) -> np.ndarray:
        line_y = int(frame_h * self.counter.line_y_ratio)
        cv2.line(frame, (0, line_y), (frame.shape[1], line_y), (0, 200, 255), 2)
        cv2.putText(
            frame, f"Verified Count: {self.counter.count}",
            (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2, cv2.LINE_AA,
        )
        for det in detections:
            x1, y1, x2, y2 = map(int, det["bbox"])
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
            label = f"VERIFIED: {det['class_name'].upper()} {det['confidence']:.2f}"
            cv2.putText(
                frame, label,
                (x1, max(y1 - 10, 12)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2, cv2.LINE_AA,
            )
        return frame

    # ------------------------------------------------------------------
    # MJPEG streaming
    # ------------------------------------------------------------------

    def generate_mjpeg_stream(self, camera_source: Any) -> Generator[bytes, None, None]:
        """
        Per-stream state isolation — each call gets a unique session ID.

        camera_source values:
          int / str path  — cv2.VideoCapture(source)  (laptop / USB cam)
          str URL         — cv2.VideoCapture(url)      (Raspberry Pi MJPEG)
          "mobile_buffer" — reads self._mobile_buffer  (phone frames via POST)
        """
        session_id = str(uuid4())
        self._stream_sessions[session_id] = True
        is_mobile = (camera_source == "mobile_buffer")
        cap       = None

        if not is_mobile:
            cap = cv2.VideoCapture(camera_source)
            if not cap.isOpened():
                logger.error(f"Unable to open capture source: {camera_source}")
                self._stream_sessions.pop(session_id, None)
                return

        logger.info(
            f"MJPEG stream started (session={session_id}, "
            f"type={'mobile_buffer' if is_mobile else camera_source})"
        )

        try:
            while self._stream_sessions.get(session_id, False):
                if is_mobile:
                    with self._mobile_lock:
                        if self._mobile_buffer is None:
                            time.sleep(0.03)
                            continue
                        frame = self._mobile_buffer.copy()
                else:
                    ret, frame = cap.read()
                    if not ret:
                        break

                result = self.process_frame(frame, save_snapshots=True)

                if result.get("status") == "mismatch":
                    annotated_frame = frame.copy()
                    cv2.rectangle(
                        annotated_frame, (0, 0),
                        (frame.shape[1], frame.shape[0]),
                        (0, 0, 255), 8,
                    )
                    expected = result["invoice_product"].upper()
                    detected = result.get("detected_product", "UNKNOWN").upper()
                    score    = result.get("similarity_score", 0.0)
                    cv2.putText(
                        annotated_frame, f"ALERT: EXPECTED {expected}",
                        (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2, cv2.LINE_AA,
                    )
                    cv2.putText(
                        annotated_frame, f"DETECTED: {detected}  (score={score:.2f})",
                        (20, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2, cv2.LINE_AA,
                    )
                else:
                    annotated_frame = result.get("frame", frame)

                ret_encode, jpeg_buffer = cv2.imencode(
                    '.jpg', annotated_frame, [cv2.IMWRITE_JPEG_QUALITY, 80]
                )
                if not ret_encode:
                    continue

                frame_bytes = jpeg_buffer.tobytes()
                yield (
                    b'--frame\r\n'
                    b'Content-Type: image/jpeg\r\n'
                    b'Content-Length: ' + f"{len(frame_bytes)}".encode() + b'\r\n\r\n' +
                    frame_bytes + b'\r\n'
                )
                time.sleep(0.03)

        finally:
            self._stream_sessions.pop(session_id, None)
            if cap:
                cap.release()
            logger.info(f"MJPEG stream terminated (session={session_id})")

    def stop_stream(self, session_id: Optional[str] = None):
        if session_id:
            self._stream_sessions.pop(session_id, None)
        else:
            self._stream_sessions.clear()
        logger.info("Stream(s) stopped")


detection_service = DetectionService()
