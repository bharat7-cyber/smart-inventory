"""
services/barcode/barcode_service.py
Decodes barcodes/QR codes from images using pyzbar.
Attempts to parse embedded product metadata (batch, dates) from QR payloads.
"""
import json
import re
import io
from datetime import date
from pathlib import Path
from typing import Optional, List, Dict, Any

from PIL import Image
import numpy as np

try:
    from pyzbar import pyzbar
    PYZBAR_AVAILABLE = True
except ImportError:
    PYZBAR_AVAILABLE = False

from core.logger import logger


# ── Date patterns found in barcode payloads ───────────────────
_DATE_FMT_PATTERNS = [
    (r"(\d{4}-\d{2}-\d{2})", "%Y-%m-%d"),
    (r"(\d{2}/\d{2}/\d{4})", "%d/%m/%Y"),
    (r"(\d{8})", "%Y%m%d"),
]


def _parse_date(text: str) -> Optional[date]:
    from datetime import datetime
    for pattern, fmt in _DATE_FMT_PATTERNS:
        m = re.search(pattern, text)
        if m:
            try:
                return datetime.strptime(m.group(1), fmt).date()
            except ValueError:
                continue
    return None


class BarcodeService:

    def scan_image_bytes(self, image_bytes: bytes) -> List[Dict[str, Any]]:
        """Decode all barcodes from raw image bytes."""
        if not PYZBAR_AVAILABLE:
            raise RuntimeError("pyzbar is not installed. Run: pip install pyzbar")

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        return self._decode(img)

    def scan_image_file(self, filepath: str) -> List[Dict[str, Any]]:
        """Decode all barcodes from an image file path."""
        if not PYZBAR_AVAILABLE:
            raise RuntimeError("pyzbar is not installed")
        img = Image.open(filepath).convert("RGB")
        return self._decode(img)

    def scan_frame(self, frame: np.ndarray) -> List[Dict[str, Any]]:
        """Decode barcodes from an OpenCV BGR frame."""
        if not PYZBAR_AVAILABLE:
            raise RuntimeError("pyzbar is not installed")
        img = Image.fromarray(frame[:, :, ::-1])   # BGR → RGB
        return self._decode(img)

    # ── Private ───────────────────────────────────────────────

    def _decode(self, img: Image.Image) -> List[Dict[str, Any]]:
        decoded_objects = pyzbar.decode(img)
        results = []

        for obj in decoded_objects:
            raw_data = obj.data.decode("utf-8", errors="ignore").strip()
            barcode_type = obj.type

            parsed = self._parse_payload(raw_data)
            parsed["barcode_value"] = raw_data
            parsed["barcode_type"] = barcode_type
            results.append(parsed)
            logger.info("Barcode decoded: type={} value={}", barcode_type, raw_data[:60])

        return results

    def _parse_payload(self, raw: str) -> Dict[str, Any]:
        """
        Try to extract product metadata from the barcode payload.
        Supports:
          - JSON:  {"product":"Lays","batch":"B001","mfg":"2024-01-01","exp":"2025-01-01"}
          - Pipe-delimited: ProductName|BatchNo|MfgDate|ExpDate
          - Plain (EAN/UPC): treat whole string as product_id
        """
        result: Dict[str, Any] = {
            "product_name": None,
            "batch_number": None,
            "manufacturing_date": None,
            "expiry_date": None,
        }

        # 1. Try JSON
        if raw.startswith("{"):
            try:
                data = json.loads(raw)
                result["product_name"] = data.get("product") or data.get("name")
                result["batch_number"] = data.get("batch") or data.get("batch_number")
                result["manufacturing_date"] = _parse_date(str(data.get("mfg", "")))
                result["expiry_date"] = _parse_date(str(data.get("exp", "") or data.get("expiry", "")))
                return result
            except json.JSONDecodeError:
                pass

        # 2. Try pipe-delimited
        if "|" in raw:
            parts = [p.strip() for p in raw.split("|")]
            if len(parts) >= 1:
                result["product_name"] = parts[0] or None
            if len(parts) >= 2:
                result["batch_number"] = parts[1] or None
            if len(parts) >= 3:
                result["manufacturing_date"] = _parse_date(parts[2])
            if len(parts) >= 4:
                result["expiry_date"] = _parse_date(parts[3])
            return result

        # 3. Plain barcode — just use value as product identifier
        # Try to extract any dates from the raw string
        result["manufacturing_date"] = None
        result["expiry_date"] = None
        return result


barcode_service = BarcodeService()
