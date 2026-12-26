"""
services/cv/mobile_camera_service.py

Service layer that wraps the mobile camera frame processing pipeline.
Keeps business logic out of the route handler so it can be called from
other parts of the system (e.g. a background worker or a test harness).

Responsibilities:
  • decode_barcodes(img_bgr) → list of (value, type) tuples
  • run_clip_recognition(img_rgb) → (product_name, confidence) | (None, 0)
  • run_yolo_detection(img_bgr) → list of detection dicts  (if detection_service available)
  • full_pipeline(img_bytes, db, session_id, invoice_item_id)
       Orchestrates all of the above and returns the structured result dict
       that mobile_camera.py returns to the client.  Routes can delegate to
       this method instead of implementing the logic inline.
"""

from __future__ import annotations

import io
import logging
import os
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    BarcodeRecord, ExpiryAlert, InvoiceItem, Product, ProductCatalog
)
from core.logger import logger

# ── Optional heavy dependencies ──────────────────────────────────────────────
try:
    from pyzbar.pyzbar import decode as pyzbar_decode
    _HAS_PYZBAR = True
except ImportError:
    _HAS_PYZBAR = False

try:
    from services.ai.embeddings_manager import embeddings_manager
    _HAS_EMBEDDINGS = True
except ImportError:
    _HAS_EMBEDDINGS = False

try:
    from services.cv.detection_service import detection_service
    _HAS_DETECTION = True
except ImportError:
    _HAS_DETECTION = False


class MobileCameraService:
    """Stateless helper — all state lives in the DB or in-memory session store."""

    # ── Barcode ──────────────────────────────────────────────────

    def decode_barcodes(self, img_bgr: np.ndarray) -> List[Tuple[str, str]]:
        """
        Returns a list of (barcode_value, barcode_type) for every code found
        in the image.  Returns [] if pyzbar is unavailable.
        """
        if not _HAS_PYZBAR:
            return []
        try:
            return [
                (bc.data.decode("utf-8", errors="ignore").strip(), bc.type)
                for bc in pyzbar_decode(img_bgr)
                if bc.data
            ]
        except Exception as e:
            logger.warning(f"[MobileCameraService] Barcode decode error: {e}")
            return []

    # ── CLIP ─────────────────────────────────────────────────────

    def run_clip_recognition(
        self,
        img_rgb: np.ndarray,
        top_k: int = 1,
        min_confidence: float = 0.50,
    ) -> Tuple[Optional[str], float]:
        """
        Runs CLIP embedding similarity search.
        Returns (product_name, confidence) of the top hit above min_confidence,
        or (None, 0.0) if nothing qualifies.
        """
        if not _HAS_EMBEDDINGS:
            return None, 0.0
        try:
            results = embeddings_manager.search_similar(img_rgb, top_k=top_k)
            if not results:
                return None, 0.0
            top = results[0]
            conf = float(top.get("score", 0.0))
            if conf < min_confidence:
                return None, conf
            return top.get("product_name"), conf
        except Exception as e:
            logger.warning(f"[MobileCameraService] CLIP error: {e}")
            return None, 0.0

    # ── YOLO detection (optional integration) ────────────────────

    def run_yolo_detection(self, img_bgr: np.ndarray) -> List[Dict[str, Any]]:
        """
        Runs the existing YOLO detection pipeline if available.
        Returns the raw list of detection dicts from detection_service.process_frame.
        """
        if not _HAS_DETECTION:
            return []
        try:
            result = detection_service.process_frame(img_bgr, save_snapshots=False)
            return result.get("detections", [])
        except Exception as e:
            logger.warning(f"[MobileCameraService] YOLO error: {e}")
            return []

    # ── DB helpers ───────────────────────────────────────────────

    async def lookup_catalog(
        self,
        db: AsyncSession,
        ean_code: str,
    ) -> Optional[ProductCatalog]:
        res = await db.execute(
            select(ProductCatalog).where(ProductCatalog.ean_code == ean_code)
        )
        return res.scalar_one_or_none()

    async def upsert_barcode_record(
        self,
        db: AsyncSession,
        barcode_value: str,
        barcode_type: str,
        product_name: Optional[str],
        catalog_row: Optional[ProductCatalog],
    ) -> BarcodeRecord:
        today = date.today()
        existing = (await db.execute(
            select(BarcodeRecord).where(
                BarcodeRecord.barcode_value == barcode_value,
                BarcodeRecord.scanned_at   >= datetime.combine(today, datetime.min.time()),
            )
        )).scalar_one_or_none()

        if existing:
            return existing

        record = BarcodeRecord(
            barcode_value = barcode_value,
            barcode_type  = barcode_type,
            product_name  = product_name or barcode_value,
            brand         = catalog_row.brand    if catalog_row else None,
            category      = catalog_row.category if catalog_row else None,
            weight        = catalog_row.sku_size  if catalog_row else None,
            scanned_at    = datetime.utcnow(),
        )
        db.add(record)
        await db.flush()
        return record

    async def check_expiry(
        self,
        db: AsyncSession,
        barcode_value: str,
    ) -> Optional[Dict]:
        rec = (await db.execute(
            select(BarcodeRecord)
            .where(BarcodeRecord.barcode_value == barcode_value)
            .order_by(BarcodeRecord.scanned_at.desc())
            .limit(1)
        )).scalar_one_or_none()

        if not rec or not rec.expiry_date:
            return None

        today           = date.today()
        days_remaining  = (rec.expiry_date - today).days
        threshold       = int(os.getenv("EXPIRY_ALERT_DAYS", "30"))

        if days_remaining > threshold:
            return {"status": "ok", "days_remaining": days_remaining}

        alert_type = "expired" if days_remaining <= 0 else "expiring_soon"

        alert = (await db.execute(
            select(ExpiryAlert).where(
                ExpiryAlert.barcode_record_id == rec.id,
                ExpiryAlert.is_resolved       == False,
            )
        )).scalar_one_or_none()

        if alert is None:
            alert = ExpiryAlert(
                barcode_record_id = rec.id,
                product_name      = rec.product_name or "Unknown",
                expiry_date       = rec.expiry_date,
                days_remaining    = days_remaining,
                alert_type        = alert_type,
            )
            db.add(alert)
        else:
            alert.days_remaining = days_remaining
            alert.alert_type     = alert_type

        return {
            "status":         alert_type,
            "expiry_date":    str(rec.expiry_date),
            "days_remaining": days_remaining,
        }

    async def update_inventory(
        self,
        db: AsyncSession,
        product_name: str,
        catalog_row: Optional[ProductCatalog],
    ) -> Dict:
        product = (await db.execute(
            select(Product).where(Product.name == product_name)
        )).scalar_one_or_none()

        is_new = product is None
        if is_new:
            product = Product(
                name          = product_name,
                category      = catalog_row.category  if catalog_row else None,
                brand         = catalog_row.brand     if catalog_row else None,
                barcode       = catalog_row.ean_code  if catalog_row else None,
                image_url     = catalog_row.image_url if catalog_row else None,
                current_stock = 0,
            )
            db.add(product)
            await db.flush()

        product.current_stock = (product.current_stock or 0) + 1
        product.updated_at    = datetime.utcnow()

        return {
            "product_name": product_name,
            "new_stock":    product.current_stock,
            "was_created":  is_new,
        }

    async def sync_invoice_item(
        self,
        db: AsyncSession,
        invoice_item_id: int,
    ) -> Optional[Dict]:
        item = await db.get(InvoiceItem, invoice_item_id)
        if not item:
            return None
        item.detected_qty += 1
        if item.detected_qty >= item.expected_qty:
            item.status = "verified"
        elif item.detected_qty > 0:
            item.status = "partial"
        return {
            "id":           item.id,
            "product_name": item.product_name,
            "detected_qty": item.detected_qty,
            "expected_qty": item.expected_qty,
            "status":       item.status,
        }

    # ── Full orchestrated pipeline ────────────────────────────────

    async def full_pipeline(
        self,
        img_bytes: bytes,
        db: AsyncSession,
        session_id: str = "",
        invoice_item_id: Optional[int] = None,
    ) -> Dict:
        """
        Complete mobile frame processing.  Returns the same structured dict
        as the POST /process-frame route endpoint.
        """
        # Decode image
        try:
            pil_img   = Image.open(io.BytesIO(img_bytes)).convert("RGB")
            img_rgb   = np.array(pil_img)
            img_bgr   = img_rgb[:, :, ::-1].copy()
        except Exception as e:
            raise ValueError(f"Invalid image bytes: {e}")

        result: Dict = {
            "session_id":    session_id,
            "barcode":       None,
            "catalog_match": None,
            "clip_match":    None,
            "yolo":          None,
            "expiry":        None,
            "inventory":     None,
            "invoice_item":  None,
        }

        # 1. Barcode
        barcodes = self.decode_barcodes(img_bgr)
        barcode_value = barcode_type = None
        if barcodes:
            barcode_value, barcode_type = barcodes[0]
            result["barcode"] = {"value": barcode_value, "type": barcode_type}

        # 2. Catalog lookup
        catalog_row = None
        if barcode_value:
            catalog_row = await self.lookup_catalog(db, barcode_value)
            if catalog_row:
                result["catalog_match"] = {
                    "ean_code":  catalog_row.ean_code,
                    "sku_name":  catalog_row.sku_name,
                    "brand":     catalog_row.brand,
                    "category":  catalog_row.category,
                    "mrp":       catalog_row.mrp,
                    "image_url": catalog_row.image_url,
                }

        # 3. CLIP recognition
        clip_name, clip_conf = self.run_clip_recognition(img_rgb)
        if clip_name:
            result["clip_match"] = {"product_name": clip_name, "confidence": clip_conf}

        # 4. YOLO detections (metadata only — not incrementing count here)
        yolo_dets = self.run_yolo_detection(img_bgr)
        if yolo_dets:
            result["yolo"] = yolo_dets

        # Canonical name
        resolved_name = (
            (catalog_row.sku_name if catalog_row else None)
            or clip_name
            or barcode_value
        )

        # 5. Barcode record + expiry
        if barcode_value:
            await self.upsert_barcode_record(
                db, barcode_value, barcode_type or "UNKNOWN",
                resolved_name, catalog_row
            )
            result["expiry"] = await self.check_expiry(db, barcode_value)

        # 6. Inventory update
        if resolved_name:
            result["inventory"] = await self.update_inventory(
                db, resolved_name, catalog_row
            )

        # 7. Invoice item sync
        if invoice_item_id:
            result["invoice_item"] = await self.sync_invoice_item(db, invoice_item_id)

        await db.commit()
        return result


mobile_camera_service = MobileCameraService()
