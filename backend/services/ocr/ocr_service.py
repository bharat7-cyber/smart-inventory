"""
services/ocr/ocr_service.py
Enhanced Spatial Row Clustering Parser optimized for multi-line wrapped text blocks.
Fixed response schema mismatch error by re-introducing the 'raw_text' attribute.
"""

import re
import io
from pathlib import Path
from typing import List, Tuple, Dict, Any
import numpy as np
from PIL import Image

try:
    import easyocr
    EASYOCR_AVAILABLE = True
except ImportError:
    EASYOCR_AVAILABLE = False

from core.logger import logger
from models.schemas import InvoiceItemCreate

BLACKLIST_WORDS = {
    "gst", "cgst", "sgst", "igst", "tax", "amount", "total", "grand total",
    "net amount", "invoice", "invoice no", "rate", "price", "discount",
    "mrp", "qty", "quantity", "hsn", "batch", "date", "value", "description", "csp", "amt"
}

class OCRService:
    _reader = None

    @classmethod
    def _get_reader(cls):
        if not EASYOCR_AVAILABLE:
            raise RuntimeError("easyocr is not installed")
        if cls._reader is None:
            logger.info("Loading EasyOCR model...")
            cls._reader = easyocr.Reader(["en"], gpu=False)
            logger.info("EasyOCR model loaded")
        return cls._reader

    async def extract_from_file(self, file_path: str) -> dict:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(file_path)

        reader = self._get_reader()
        results = reader.readtext(str(path), detail=1, paragraph=False)
        
        extracted_items, confidences, raw_text_log = self._process_spatial_ocr(results)
        avg_confidence = float(np.mean(confidences)) if confidences else 0.0

        return {
            "raw_text": raw_text_log,
            "extracted_items": extracted_items,
            "confidence": round(avg_confidence, 4),
        }

    async def extract_from_bytes(self, image_bytes: bytes) -> dict:
        reader = self._get_reader()
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img_array = np.array(image)

        results = reader.readtext(img_array, detail=1, paragraph=False)
        
        extracted_items, confidences, raw_text_log = self._process_spatial_ocr(results)
        avg_confidence = float(np.mean(confidences)) if confidences else 0.0

        return {
            "raw_text": raw_text_log,
            "extracted_items": extracted_items,
            "confidence": round(avg_confidence, 4),
        }

    def _process_spatial_ocr(self, results: list) -> Tuple[List[InvoiceItemCreate], List[float], str]:
        if not results:
            return [], [], ""

        # Sort primarily by top Y-coordinate to evaluate horizontal flow sequence
        sorted_results = sorted(results, key=lambda x: x[0][0][1])
        
        raw_lines: List[List[Dict[str, Any]]] = []
        heights = [abs(res[0][2][1] - res[0][0][1]) for res in sorted_results]
        
        # Line grouping height constraint (strict for line identification)
        line_threshold = np.median(heights) * 0.4 if heights else 8.0

        for res in sorted_results:
            bbox, text, conf = res
            text = text.strip()
            if not text:
                continue
            
            y_center = (bbox[0][1] + bbox[2][1]) / 2.0
            x_left = bbox[0][0]

            placed = False
            for line in raw_lines:
                line_y_center = sum((item['bbox'][0][1] + item['bbox'][2][1]) / 2.0 for item in line) / len(line)
                if abs(y_center - line_y_center) < line_threshold:
                    line.append({'bbox': bbox, 'text': text, 'conf': conf, 'x': x_left, 'y': y_center})
                    placed = True
                    break
            
            if not placed:
                raw_lines.append([{'bbox': bbox, 'text': text, 'conf': conf, 'x': x_left, 'y': y_center}])

        # Sort layout sequences left-to-right horizontally
        structured_lines = []
        raw_strings_list = []
        for line in raw_lines:
            line.sort(key=lambda item: item['x'])
            line_text = " ".join([item['text'] for item in line])
            raw_strings_list.append(line_text)
            line_y_avg = sum(item['y'] for item in line) / len(line)
            line_conf = [item['conf'] for item in line]
            structured_lines.append({'text': line_text, 'y': line_y_avg, 'conf': line_conf})

        raw_text_summary = "\n".join(raw_strings_list)

        # Step 2: Merge multi-line wrapped text rows
        merged_rows = []
        row_height_avg = np.median(heights) if heights else 20.0
        merge_y_threshold = row_height_avg * 1.5 

        i = 0
        while i < len(structured_lines):
            current_line = structured_lines[i]
            current_text = current_line['text']
            combined_conf = list(current_line['conf'])
            
            while i + 1 < len(structured_lines):
                next_line = structured_lines[i + 1]
                next_text = next_line['text']
                
                next_has_qty = bool(re.match(r'^\d+\s*(?:BO|PCS?|PC|BOX|B0|BATTLE|POUCH)?\b', next_text, re.IGNORECASE))
                distance_check = abs(next_line['y'] - current_line['y']) < merge_y_threshold
                
                if not next_has_qty and distance_check:
                    if not any(tot in next_text.lower() for tot in ["total amount", "item/qty"]):
                        current_text += " " + next_text
                        combined_conf.extend(next_line['conf'])
                    i += 1
                else:
                    break
            
            merged_rows.append({'text': current_text, 'conf': combined_conf})
            i += 1

        # Step 3: Extract tokens, sanitize pricing records, and construct schemas
        final_items = []
        all_confidences = []

        for row in merged_rows:
            text_payload = row['text']
            
            if any(black in text_payload.lower() for black in BLACKLIST_WORDS if len(black) > 3):
                if not any(token in text_payload.upper() for token in ["PC", "BOX", "PCS", "BATTLE", "POUCH"]):
                    continue

            parsed_item = self._parse_row_tokens(text_payload)
            if parsed_item:
                final_items.append(parsed_item)
                all_confidences.extend(row['conf'])

        return final_items, all_confidences, raw_text_summary

    def _parse_row_tokens(self, line: str) -> Any:
        line = re.sub(r'\s+', ' ', line).strip()

        qty_match = re.match(r'^(\d+)\s*(?:BO|PCS|PC|BOX|B0|BATTLE|POUCH)?\b(.*)', line, re.IGNORECASE)
        if not qty_match:
            return None

        try:
            qty = int(qty_match.group(1))
        except ValueError:
            return None

        remaining_payload = qty_match.group(2).strip()

        # Step 4: Strict filtering of noise values leaked from side columns
        # Eliminate overall sums, aggregate trailing markers and accidental calculations
        remaining_payload = re.sub(r'\b(?:TOTAL|ITEM/QTY|TEMIOTY|QQ|SLOQ|M\d+)\b.*', '', remaining_payload, flags=re.IGNORECASE)
        remaining_payload = re.sub(r'\b\d{3,}.*', '', remaining_payload) # Drop any final price/amount chunk extensions
        remaining_payload = re.sub(r'\b\d+\.\d{2}\b', '', remaining_payload) # Drop standalone decimal metrics
        remaining_payload = re.sub(r'[\+\-\/]\s*o{3,}', '', remaining_payload, flags=re.IGNORECASE) # Clean literal image residue like '+ooo'
        remaining_payload = re.sub(r'(?<=\d)[>\?](?=\d)', '*', remaining_payload) # Rebuild packaging layout arrays

        product_name = self._clean_product_name(remaining_payload)
        
        if len(product_name) < 4 or self._is_spurious_metric(product_name):
            return None

        logger.info(f"Structured Record Generated -> Product: {product_name} | Expected Qty: {qty}")
        return InvoiceItemCreate(product_name=product_name, expected_qty=qty)

    def _clean_product_name(self, name: str) -> str:
        name = re.sub(r'\b(?:ED|OPCS|RS|MRP|CSP|AMT)\b', '', name, flags=re.IGNORECASE)
        name = re.sub(r'[^a-zA-Z0-9\s\-\+\.\*\[\]]', '', name)
        name = re.sub(r'\s+', ' ', name)
        return name.strip().upper()

    def _is_spurious_metric(self, name: str) -> bool:
        alpha_count = sum(c.isalpha() for c in name)
        if alpha_count < 3:
            return True
        return False

ocr_service = OCRService()