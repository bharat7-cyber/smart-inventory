"""
api/routes/detection.py
Real-time detection, product switching, and verification report endpoints.
Integrated with the CLIP Semantic Visual Verification Architecture.
"""
import io
import os
import time
from datetime import datetime
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from sqlalchemy.orm import selectinload
import numpy as np
from PIL import Image

from db.database import get_db
from db.models import Invoice, InvoiceItem, Detection, Snapshot, VerificationReport, Product
from models.schemas import (
    DetectionCreate, DetectionOut, SwitchProductRequest,
    SwitchProductResponse, LiveStatusOut, VerificationReportOut
)
from services.cv.detection_service import detection_service
from api.deps import get_current_user
from core.logger import logger
from services.ai.product_memory_service import product_memory_service
from services.ai.product_context_service import product_context_service
from services.ai.global_product_service import global_product_service
from services.ai.product_normalization_service import product_normalization_service

# Mobile relay store — imported lazily to avoid circular imports at module load
from services.cv.mobile_relay_store import mobile_relay_store

router = APIRouter(prefix="/detection", tags=["Detection & Verification"])


# ── Live Video Stream Channel ──────────────────────────────────

@router.get("/video-feed")
async def get_video_feed(
    camera_type: str = Query("laptop"),
    camera_index: Optional[int] = Query(None),
    # Mobile-specific: session_id created by POST /api/mobile-camera/session
    session_id: Optional[str] = Query(None),
):
    """
    Returns a continuous multipart/x-mixed-replace live image stream
    compatible with native HTML <img> elements.

    camera_type values
    ──────────────────
    laptop   → local webcam opened by OpenCV (existing behaviour)
    pi       → remote MJPEG URL from Raspberry Pi (existing behaviour)
    mobile   → relay of JPEG frames pushed by the phone to
               POST /api/mobile-camera/ingest/{session_id}
               Requires session_id query param.
    """

    # ── NEW: Mobile relay branch ──────────────────────────────────────────
    if camera_type == "mobile":
        if not session_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="session_id is required for camera_type=mobile. "
                       "Call POST /api/mobile-camera/session first.",
            )
        session = mobile_relay_store.get_session(session_id)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Mobile session '{session_id}' not found or has expired.",
            )
        logger.info(
            f"Starting mobile MJPEG relay. session_id={session_id}"
        )
        return StreamingResponse(
            mobile_relay_store.mjpeg_generator(session_id),
            media_type="multipart/x-mixed-replace; boundary=frame",
        )

    # ── Existing laptop / Pi branches (unchanged) ─────────────────────────
    if camera_type == "raspberry":
        camera_source = os.getenv("RPI_CAMERA_STREAM_URL", "http://192.168.1.100:8000/stream.mjpg")
    else:
        # Agar query param me variable aaye to wo use karein, nahi to .env se fallback index uthaye
        if camera_index is not None:
            camera_source = camera_index
        else:
            try:
                camera_source = int(os.getenv("WEBCAM_INDEX", 0))
            except ValueError:
                camera_source = 0  # Ultimate fallback to default index 0

    logger.info(f"Initiating live camera feed channel. Source Profile: {camera_type} | Source Destination: {camera_source}")

    try:
        return StreamingResponse(
            detection_service.generate_mjpeg_stream(camera_source),
            media_type="multipart/x-mixed-replace; boundary=frame"
        )
    except Exception as e:
        logger.error(f"Error initializing live video streaming thread: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Streaming initialization failed: {str(e)}"
        )


@router.post("/teach/{item_id}")
async def teach_product(item_id: int, db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    """Save the object now in front of the camera as this invoice item's product."""
    from db.models import InvoiceItem

    item = await db.get(InvoiceItem, item_id)
    if item is None:
        raise HTTPException(404, "Item not found")
    try:
        photos = detection_service.teach(item.product_name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"product": item.product_name, "photos": photos}


@router.post("/stop-feed")
async def stop_video_feed():
    """Suspends frame extraction loop processing layers across hardware capture blocks."""
    detection_service.stop_stream()
    logger.info("Live streaming context infrastructure suspended.")
    return {"status": "Streaming infrastructure suspended successfully."}


# ── Live Status ────────────────────────────────────────────────

@router.get("/live-status/{invoice_id}", response_model=LiveStatusOut)
async def get_live_status(
    invoice_id: int,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Returns current detection state for an invoice."""
    inv = await _load_invoice(invoice_id, db)
    if not inv:
        raise HTTPException(404, "Invoice not found")

    active_item = next((i for i in inv.items if i.is_active), None)

    # Synchronize persistent DB tables with memory engine tracker values during active feeds
    if active_item:
        active_item.detected_qty = detection_service.counter.count
        _update_item_status(active_item)
        await db.commit()

    items_data = [
        {
            "id": i.id,
            "product_name": i.product_name,
            "expected_qty": i.expected_qty,
            "detected_qty": i.detected_qty,
            "status": i.status,
            "is_active": i.is_active,
            "is_paused": i.is_paused,
            "missing": max(0, i.expected_qty - i.detected_qty),
        }
        for i in inv.items
    ]

    return LiveStatusOut(
        invoice_id=invoice_id,
        active_product=active_item.product_name if active_item else None,
        active_item_id=active_item.id if active_item else None,
        items=items_data,
    )


# ── Activate Product ───────────────────────────────────────────

@router.post("/activate/{invoice_item_id}")
async def activate_product(
    invoice_item_id: int,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    print("\n\n========================")
    print("ACTIVATE ROUTE HIT")
    print("ITEM ID =", invoice_item_id)
    print("========================\n\n")
  
    item = await _get_item(invoice_item_id, db)

    # Deactivate others in same invoice
    await db.execute(
        update(InvoiceItem)
        .where(InvoiceItem.invoice_id == item.invoice_id, InvoiceItem.id != invoice_item_id)
        .values(is_active=False, is_paused=True)
    )
    item.is_active = True
    item.is_paused = False

    # Synchronize visual verification context instead of old text matching logic
    print(f"[CLIP VERIFICATION INITIALIZED] Matching target: {item.product_name}")
    detection_service.set_active_invoice_product(item.product_name)

    await product_context_service.prepare(item.product_name)
    detection_service.reset_counter()
    detection_service.counter.count = item.detected_qty

    await db.commit()
    return {"message": f"Activated visual mapping for: {item.product_name}", "item_id": invoice_item_id}


# ── Product Switching ──────────────────────────────────────────

@router.post("/switch-product", response_model=SwitchProductResponse)
async def switch_product(
    payload: SwitchProductRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user)
):
    """Changes the camera's active tracking lane context to a new item row."""
    # Robust fallback added to gracefully handle payload schema field variances
    item_id = getattr(
        payload,
        "invoice_item_id",
        getattr(payload, "target_item_id", None)
    )

    if item_id is None:
        raise HTTPException(
            status_code=400,
            detail="invoice_item_id or target_item_id required"
        )
    item = await _get_item(item_id, db)
    
    # Surgical string normalization injection
    canonical_name, confidence = product_normalization_service.normalize_product_name(item.product_name)
    logger.info(f"OCR Normalization: mapping '{item.product_name}' -> '{canonical_name}' (conf: {confidence})")
    
    # Establish context targets using the normalized string reference
    if hasattr(detection_service, "set_active_product"):
        detection_service.set_active_product(canonical_name)
    else:
        detection_service.set_active_invoice_product(canonical_name)

    """
    Pause current active product, save its count, and activate target product.
    """
    inv = await _load_invoice(payload.invoice_id, db)
    if not inv:
        raise HTTPException(404, "Invoice not found")

    # Pause currently active item
    current_active = next((i for i in inv.items if i.is_active), None)
    paused_name = None
    
    # FIX: Replaced direct field references with generalized `item_id` variable to support alternate payloads
    if current_active and current_active.id != item_id:
        current_active.is_active = False
        current_active.is_paused = True
        # Track live count memory states inside persistence engine registers before context changes
        current_active.detected_qty = detection_service.counter.count
        _update_item_status(current_active)
        paused_name = current_active.product_name
        logger.info(f"Paused {paused_name} at count={current_active.detected_qty}")

    # Activate target
    # FIX: Uniformly applied fallback `item_id` variable verification check instead of potential missing attribute reference
    target = next((i for i in inv.items if i.id == item_id), None)
    if not target:
        raise HTTPException(404, "Target invoice item not found")

    # Inject the canonical name substitution to propagate string normalization downward
    if canonical_name:
        target.product_name = canonical_name

    # Restore previous count if resuming a paused product
    resume_count = target.detected_qty if target.is_paused else 0
    target.is_active = True
    target.is_paused = False

    # Switch verification module to target context product embeddings
    detection_service.set_active_invoice_product(target.product_name)
    await product_context_service.prepare(target.product_name)
    detection_service.reset_counter()
    detection_service.counter.count = resume_count

    await db.commit()
    return SwitchProductResponse(
        message=f"Switched to {target.product_name}",
        paused_product=paused_name,
        active_product=target.product_name,
        active_item_id=target.id,
    )


# ── Record Detection Event ─────────────────────────────────────

@router.post("/record", response_model=DetectionOut, status_code=201)
async def record_detection(
    payload: DetectionCreate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Record a single detection crossing event from the RPi camera."""
    item = await _get_item(payload.invoice_item_id, db)

    detection = Detection(
        invoice_item_id=payload.invoice_item_id,
        product_name=payload.product_name,
        confidence=payload.confidence,
        bbox_x1=payload.bbox[0], bbox_y1=payload.bbox[1],
        bbox_x2=payload.bbox[2], bbox_y2=payload.bbox[3],
        frame_id=payload.frame_id,
        crossed_line=payload.crossed_line,
    )
    db.add(detection)

    if payload.crossed_line:
        item.detected_qty += 1
        _update_item_status(item)
        detection_service.counter.count = item.detected_qty

    await db.commit()
    await db.refresh(detection)
    return detection


# ── Process Frame (base64 or file upload) ─────────────────────

@router.post("/process-frame/{invoice_item_id}")
async def process_frame(
    invoice_item_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Accept a JPEG frame from RPi, run YOLO with embedding validation,
    return detections and updated count, or abort on mismatch logs.
    """
    item = await _get_item(invoice_item_id, db)
    
    # Synchronize active alignment expectations inside detection service instance
    detection_service.set_active_invoice_product(item.product_name)
    detection_service.counter.count = item.detected_qty

    # NEW FEATURE: Image conversion exception safety guard
    try:
        img_bytes = await file.read()
        img_array = np.array(Image.open(io.BytesIO(img_bytes)).convert("RGB"))[:, :, ::-1]  # RGB→BGR
    except Exception as image_err:
        logger.error(f"Failed to process uploaded frame media content: {str(image_err)}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or corrupted image format bytes provided: {str(image_err)}"
        )

    # NEW FEATURE: Metric tracking layer for performance metrics instrumentation
    start_inference = time.perf_counter()
    result = detection_service.process_frame(img_array, save_snapshots=True)
    latency_ms = (time.perf_counter() - start_inference) * 1000.0
    logger.debug(f"Frame analysis latency summary layer execution took: {latency_ms:.2f}ms")

    # Requirements Rule #8: Return immediately when verification fails on structural mismatch
    if result.get("status") == "mismatch":
        # FIX: Cleaned typo double string output log "mismatch mismatch"
        logger.warning(f"Aborting persistence pipelines. Active Product {item.product_name} mismatch identified.")
        return {
            "status": "mismatch",
            "invoice_product": result.get("invoice_product"),
            "detected_product": result.get("detected_product"),
            "similarity_score": result.get("similarity_score"),
            "latency_ms": latency_ms
        }

    # Persist crossing events safely when verification states pass (MATCH)
    item.detected_qty = result["count"]
    _update_item_status(item)

    # Capture the highest verification similarity score for quality gate controls
    frame_similarity = result.get("similarity_score", 0.0)

    for det in result["detections"]:
        if det.get("crossed_line") and "snapshot_path" in det:
            snap = Snapshot(
                product_id=item.product_id,
                product_name=item.product_name,
                image_path=det["snapshot_path"],
                invoice_item_id=invoice_item_id,
            )
            db.add(snap)
            
            # Require a high confidence threshold (>= 0.88) to prevent memory poisoning
            if frame_similarity >= 0.88:
                await product_memory_service.learn(
                    product_name=item.product_name,
                    image_path=det["snapshot_path"]
                )
            else:
                logger.info(f"Snapshot saved but bypassed auto-learning to avoid poisoning (score: {frame_similarity})")

    await db.commit()
    return {
        "status": "match",
        "count": result["count"],
        "detections": len(result["detections"]),
        "detected_qty": item.detected_qty,
        "expected_qty": item.expected_qty,
        "status_summary": item.status,
        "snapshots_saved": result["snapshots"],
        "latency_ms": latency_ms
    }


# ── Finalise / Generate Report ─────────────────────────────────

@router.post("/finalize/{invoice_id}", response_model=VerificationReportOut)
async def finalize_invoice(
    invoice_id: int,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Generate final verification report for an invoice."""
    inv = await _load_invoice(invoice_id, db)
    if not inv:
        raise HTTPException(404, "Invoice not found")

    # Halt streaming loops running across active background threads
    detection_service.stop_stream()

    # Save the live count first, so the report matches what was on screen.
    active = next((i for i in inv.items if i.is_active), None)
    if active:
        active.detected_qty = detection_service.counter.count
        _update_item_status(active)

    total_expected = sum(i.expected_qty for i in inv.items)
    total_detected = sum(i.detected_qty for i in inv.items)
    total_missing = sum(max(0, i.expected_qty - i.detected_qty) for i in inv.items)
    total_extra = sum(max(0, i.detected_qty - i.expected_qty) for i in inv.items)

    # Determine overall status
    if total_missing == 0 and total_extra == 0:
        inv_status = "verified"
    elif total_missing > 0:
        inv_status = "partial"
    else:
        inv_status = "extra"

    # Update invoice status
    inv.status = inv_status
    inv.verified_at = datetime.utcnow()

    # Deactivate all items
    for item in inv.items:
        item.is_active = False
        _update_item_status(item)

    # Create/update report
    report_res = await db.execute(
        select(VerificationReport).where(VerificationReport.invoice_id == invoice_id)
    )
    report = report_res.scalar_one_or_none()
    if report is None:
        report = VerificationReport(invoice_id=invoice_id)
        db.add(report)

    report.total_expected = total_expected
    report.total_detected = total_detected
    report.total_missing = total_missing
    report.total_extra = total_extra
    report.status = inv_status

    # Update product stock
    for item in inv.items:
        if item.product_id:
            product = await db.get(Product, item.product_id)
            if product:
                product.current_stock += item.detected_qty
                product.last_sold_date = datetime.utcnow()

    await db.commit()
    await db.refresh(report)

    # Add invoice number to response manually
    result = VerificationReportOut.model_validate(report)
    result.invoice_number = inv.invoice_number
    return result


# ── Reports List ───────────────────────────────────────────────

@router.get("/reports/all", response_model=List[VerificationReportOut])
async def list_reports(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
    limit: int = 50,
    offset: int = 0,
):
    result = await db.execute(
        select(VerificationReport)
        .options(selectinload(VerificationReport.invoice))
        .order_by(VerificationReport.generated_at.desc())
        .limit(limit).offset(offset)
    )
    reports = result.scalars().all()

    enriched = []
    for r in reports:
        out = VerificationReportOut.model_validate(r)
        if r.invoice:
            out.invoice_number = r.invoice.invoice_number
        else:
            inv = await db.get(Invoice, r.invoice_id)
            if inv:
                out.invoice_number = inv.invoice_number
        enriched.append(out)
    return enriched


# ── Helpers ────────────────────────────────────────────────────

async def _load_invoice(invoice_id: int, db: AsyncSession):
    result = await db.execute(
        select(Invoice)
        .options(selectinload(Invoice.items))
        .where(Invoice.id == invoice_id)
    )
    return result.scalar_one_or_none()


async def _get_item(item_id: int, db: AsyncSession) -> InvoiceItem:
    item = await db.get(InvoiceItem, item_id)
    if not item:
        raise HTTPException(404, "Invoice item not found")
    return item


def _update_item_status(item: InvoiceItem):
    if item.detected_qty >= item.expected_qty:
        item.status = "verified"
    elif item.detected_qty > 0:
        item.status = "partial"
    else:
        item.status = "pending"
