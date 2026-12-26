"""
Barcode Reader Integration
Supports QR codes, EAN, UPC, Code128, etc.
"""

import cv2
import numpy as np
import logging
from typing import Optional, List, Tuple, Dict
from dataclasses import dataclass
from enum import Enum
import sqlite3

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class BarcodeType(Enum):
    QR_CODE = "QR"
    EAN_13 = "EAN13"
    EAN_8 = "EAN8"
    UPC_A = "UPCA"
    CODE_128 = "CODE128"
    CODE_39 = "CODE39"
    UNKNOWN = "UNKNOWN"


@dataclass
class BarcodeDetection:
    barcode_data: str
    barcode_type: BarcodeType
    confidence: float
    bbox: Tuple[int, int, int, int]  # x1, y1, x2, y2
    center: Tuple[int, int]


class BarcodeReader:
    """
    Barcode reading with multiple backends
    Supports pyzbar (hardware accelerated) and OpenCV-based detection
    """
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.use_pyzbar = self._init_pyzbar()
        
        if not self.use_pyzbar:
            logger.warning("pyzbar not available, using fallback detection")
    
    def _init_pyzbar(self) -> bool:
        """Try to import pyzbar"""
        try:
            from pyzbar import pyzbar
            self.pyzbar = pyzbar
            logger.info("pyzbar initialized successfully")
            return True
        except ImportError:
            logger.warning("pyzbar not installed. Install: pip install pyzbar")
            return False
    
    def read_from_image(self, image: np.ndarray) -> Optional[str]:
        """
        Read single barcode from image
        Returns barcode string if found
        """
        detections = self.detect_barcodes(image)
        
        if detections:
            # Return first (highest confidence) barcode
            return detections[0].barcode_data
        
        return None
    
    def detect_barcodes(self, image: np.ndarray) -> List[BarcodeDetection]:
        """
        Detect all barcodes in image
        Returns list of BarcodeDetection objects
        """
        if self.use_pyzbar:
            return self._detect_pyzbar(image)
        else:
            return self._detect_opencv(image)
    
    def _detect_pyzbar(self, image: np.ndarray) -> List[BarcodeDetection]:
        """Detect using pyzbar (recommended)"""
        try:
            detections = []
            
            # Decode barcodes
            decoded_objects = self.pyzbar.decode(image)
            
            for obj in decoded_objects:
                # Extract data
                barcode_data = obj.data.decode('utf-8')
                barcode_type = self._parse_barcode_type(obj.type)
                
                # Get bounding box
                (x, y, w, h) = obj.rect
                x1, y1, x2, y2 = x, y, x + w, y + h
                
                # Calculate center
                cx = (x1 + x2) // 2
                cy = (y1 + y2) // 2
                
                detection = BarcodeDetection(
                    barcode_data=barcode_data,
                    barcode_type=barcode_type,
                    confidence=1.0,  # pyzbar doesn't provide confidence
                    bbox=(x1, y1, x2, y2),
                    center=(cx, cy)
                )
                
                detections.append(detection)
            
            logger.debug(f"pyzbar found {len(detections)} barcodes")
            return detections
            
        except Exception as e:
            logger.error(f"pyzbar detection error: {e}")
            return []
    
    def _detect_opencv(self, image: np.ndarray) -> List[BarcodeDetection]:
        """
        Fallback detection using OpenCV
        Less accurate but requires no external dependencies
        """
        try:
            detections = []
            
            # Convert to grayscale
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            
            # Edge detection
            edges = cv2.Canny(gray, 50, 150)
            
            # Find contours
            contours, _ = cv2.findContours(edges, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
            
            # Look for rectangular contours (barcode candidates)
            for contour in contours:
                x, y, w, h = cv2.boundingRect(contour)
                
                # Filter by aspect ratio (barcodes are typically wider than tall)
                aspect_ratio = w / max(h, 1)
                
                if 2 < aspect_ratio < 10 and w > 50 and h > 20:
                    # Extract barcode region
                    roi = gray[y:y+h, x:x+w]
                    
                    # Try to decode (this is a simplified approach)
                    # In production, use pyzbar for better results
                    confidence = self._estimate_barcode_confidence(roi)
                    
                    if confidence > 0.5:
                        detection = BarcodeDetection(
                            barcode_data="",  # Can't decode without pyzbar
                            barcode_type=BarcodeType.UNKNOWN,
                            confidence=confidence,
                            bbox=(x, y, x+w, y+h),
                            center=(x + w//2, y + h//2)
                        )
                        detections.append(detection)
            
            # Sort by confidence
            detections.sort(key=lambda x: x.confidence, reverse=True)
            
            logger.debug(f"OpenCV found {len(detections)} potential barcodes")
            return detections
            
        except Exception as e:
            logger.error(f"OpenCV detection error: {e}")
            return []
    
    def _estimate_barcode_confidence(self, roi: np.ndarray) -> float:
        """Estimate barcode confidence from ROI"""
        try:
            # Calculate vertical gradient (bars should have strong vertical gradients)
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
            gradient = cv2.morphologyEx(roi, cv2.MORPH_GRADIENT, kernel)
            
            # High variance in gradient indicates barcode pattern
            mean, std = cv2.meanStdDev(gradient)
            
            # Normalize to 0-1
            confidence = min(1.0, std[0][0] / 255.0)
            
            return confidence
            
        except Exception as e:
            logger.error(f"Confidence estimation error: {e}")
            return 0.0
    
    def _parse_barcode_type(self, pyzbar_type: str) -> BarcodeType:
        """Convert pyzbar type to BarcodeType enum"""
        type_mapping = {
            'QRCODE': BarcodeType.QR_CODE,
            'EAN13': BarcodeType.EAN_13,
            'EAN8': BarcodeType.EAN_8,
            'UPCA': BarcodeType.UPC_A,
            'CODE128': BarcodeType.CODE_128,
            'CODE39': BarcodeType.CODE_39,
        }
        
        return type_mapping.get(pyzbar_type, BarcodeType.UNKNOWN)
    
    def lookup_product_by_barcode(self, barcode: str) -> Optional[Dict]:
        """Look up product by barcode in database"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT id, name, category, price
                FROM products
                WHERE barcode = ? OR sku = ?
            """, (barcode, barcode))
            
            row = cursor.fetchone()
            conn.close()
            
            if row:
                return {
                    'product_id': row[0],
                    'name': row[1],
                    'category': row[2],
                    'price': row[3],
                    'barcode': barcode
                }
            
        except Exception as e:
            logger.error(f"Barcode lookup error: {e}")
        
        return None
    
    def add_barcode_to_product(self, product_id: int, barcode: str) -> bool:
        """Add or update barcode for product"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                UPDATE products
                SET barcode = ?
                WHERE id = ?
            """, (barcode, product_id))
            
            conn.commit()
            conn.close()
            
            logger.info(f"Added barcode {barcode} to product {product_id}")
            return True
            
        except Exception as e:
            logger.error(f"Error adding barcode: {e}")
            return False
    
    def batch_read(self, images: List[np.ndarray]) -> List[Dict]:
        """Read barcodes from multiple images"""
        results = []
        
        for i, image in enumerate(images):
            barcodes = self.detect_barcodes(image)
            
            for barcode in barcodes:
                product = self.lookup_product_by_barcode(barcode.barcode_data)
                
                results.append({
                    'image_index': i,
                    'barcode': barcode.barcode_data,
                    'type': barcode.barcode_type.value,
                    'confidence': barcode.confidence,
                    'bbox': barcode.bbox,
                    'product': product
                })
        
        return results
    
    def generate_barcode_report(self, barcode: str) -> Dict:
        """Generate report for barcode"""
        product = self.lookup_product_by_barcode(barcode)
        
        if not product:
            return {'status': 'not_found', 'barcode': barcode}
        
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Get detection history
            cursor.execute("""
                SELECT COUNT(*) FROM snapshot_frames
                WHERE barcode = ?
            """, (barcode,))
            
            detection_count = cursor.fetchone()[0]
            
            # Get recent detections
            cursor.execute("""
                SELECT timestamp, confidence FROM snapshot_frames
                WHERE barcode = ?
                ORDER BY timestamp DESC
                LIMIT 10
            """, (barcode,))
            
            recent = cursor.fetchall()
            conn.close()
            
            return {
                'status': 'found',
                'product': product,
                'total_detections': detection_count,
                'recent_detections': [
                    {
                        'timestamp': r[0],
                        'confidence': r[1]
                    }
                    for r in recent
                ]
            }
            
        except Exception as e:
            logger.error(f"Error generating report: {e}")
            return {'status': 'error', 'error': str(e)}


class BarcodeValidator:
    """Validate and format barcodes"""
    
    @staticmethod
    def validate_ean13(barcode: str) -> bool:
        """Validate EAN-13 checksum"""
        if len(barcode) != 13 or not barcode.isdigit():
            return False
        
        # Calculate checksum
        total = sum(int(barcode[i]) * (1 if i % 2 == 0 else 3) 
                   for i in range(12))
        checksum = (10 - (total % 10)) % 10
        
        return int(barcode[12]) == checksum
    
    @staticmethod
    def validate_ean8(barcode: str) -> bool:
        """Validate EAN-8 checksum"""
        if len(barcode) != 8 or not barcode.isdigit():
            return False
        
        # Calculate checksum
        total = sum(int(barcode[i]) * (3 if i % 2 == 0 else 1) 
                   for i in range(7))
        checksum = (10 - (total % 10)) % 10
        
        return int(barcode[7]) == checksum
    
    @staticmethod
    def format_barcode(barcode: str, barcode_type: BarcodeType) -> str:
        """Format barcode for storage"""
        # Remove whitespace
        clean = barcode.strip()
        
        # Add leading zeros if needed
        if barcode_type == BarcodeType.EAN_13 and len(clean) < 13:
            clean = clean.zfill(13)
        elif barcode_type == BarcodeType.EAN_8 and len(clean) < 8:
            clean = clean.zfill(8)
        
        return clean
    
    @staticmethod
    def is_valid(barcode: str, barcode_type: BarcodeType) -> bool:
        """Validate barcode based on type"""
        if barcode_type == BarcodeType.EAN_13:
            return BarcodeValidator.validate_ean13(barcode)
        elif barcode_type == BarcodeType.EAN_8:
            return BarcodeValidator.validate_ean8(barcode)
        else:
            return len(barcode) > 0


# Production-ready detector with preprocessing
class ProductionBarcodeReader(BarcodeReader):
    """Enhanced barcode reader with preprocessing and fallback strategies"""
    
    def detect_barcodes(self, image: np.ndarray) -> List[BarcodeDetection]:
        """Enhanced detection with preprocessing"""
        
        detections = []
        
        # Try original image
        detections.extend(super().detect_barcodes(image))
        
        if detections:
            return detections
        
        # Try with preprocessing
        preprocessing_strategies = [
            ("Grayscale + Threshold", self._preprocess_threshold),
            ("Histogram Equalization", self._preprocess_histogram),
            ("Morphological Cleaning", self._preprocess_morphology),
        ]
        
        for strategy_name, preprocess_fn in preprocessing_strategies:
            processed = preprocess_fn(image)
            detections.extend(super().detect_barcodes(processed))
            
            if detections:
                logger.debug(f"Barcode found using {strategy_name}")
                return detections
        
        return detections
    
    @staticmethod
    def _preprocess_threshold(image: np.ndarray) -> np.ndarray:
        """Threshold preprocessing"""
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
        return cv2.cvtColor(thresh, cv2.COLOR_GRAY2BGR)
    
    @staticmethod
    def _preprocess_histogram(image: np.ndarray) -> np.ndarray:
        """Histogram equalization preprocessing"""
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        equalized = cv2.equalizeHist(gray)
        return cv2.cvtColor(equalized, cv2.COLOR_GRAY2BGR)
    
    @staticmethod
    def _preprocess_morphology(image: np.ndarray) -> np.ndarray:
        """Morphological cleaning preprocessing"""
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        
        # Close gaps
        closed = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
        
        # Open noise
        opened = cv2.morphologyEx(closed, cv2.MORPH_OPEN, kernel)
        
        return cv2.cvtColor(opened, cv2.COLOR_GRAY2BGR)
