"""
Detection Pipeline
Priority: YOLO → Snapshot Memory → Catalog → Global Search
"""

import cv2
import numpy as np
import sqlite3
import logging
from typing import List, Optional, Dict, Tuple
from dataclasses import dataclass
from datetime import datetime
import threading
from ultralytics import YOLO

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class Detection:
    """Detection result"""
    product_id: int
    product_name: str
    confidence: float
    detection_source: str  # 'yolo', 'snapshot_memory', 'catalog', 'unknown'
    bbox: Tuple[int, int, int, int]  # x1, y1, x2, y2
    yolo_class: Optional[str] = None
    barcode: Optional[str] = None
    snapshot_id: Optional[int] = None
    similarity_score: Optional[float] = None


class DetectionPipeline:
    """
    Production detection pipeline
    
    Detection flow:
    1. YOLO → real-time detection with confidence filtering
    2. Snapshot Memory → similarity matching against recent frames
    3. Catalog Search → FAISS similarity search in product catalog
    4. Unknown → track unknown products for manual review
    """
    
    def __init__(self, 
                 db_path: str,
                 yolo_model: str = 'yolov8m.pt',
                 snapshot_manager=None,
                 embeddings_manager=None,
                 barcode_reader=None):
        self.db_path = db_path
        self.snapshot_manager = snapshot_manager
        self.embeddings_manager = embeddings_manager
        self.barcode_reader = barcode_reader
        
        # Load YOLO
        logger.info(f"Loading YOLO model: {yolo_model}")
        self.yolo = YOLO(yolo_model)
        self.device = self.yolo.device
        
        # Confidence thresholds
        self.yolo_confidence_threshold = 0.5
        self.snapshot_similarity_threshold = 0.75
        self.catalog_similarity_threshold = 0.70
        
        # Batch processing
        self.batch_lock = threading.RLock()
        self.batch_detections = []
    
    def detect(self, frame: np.ndarray, 
              camera_source: str = 'webcam',
              use_snapshot_memory: bool = True,
              use_catalog_search: bool = True,
              return_all_candidates: bool = False) -> List[Detection]:
        """
        Full detection pipeline
        Returns list of Detection objects
        """
        detections = []
        
        # Step 1: YOLO Detection
        yolo_results = self._yolo_detect(frame)
        
        for result in yolo_results:
            x1, y1, x2, y2 = map(int, result['bbox'])
            confidence = result['confidence']
            yolo_class = result['class_name']
            
            # Crop region for similarity search
            crop = frame[y1:y2, x1:x2]
            
            detection_data = {
                'bbox': (x1, y1, x2, y2),
                'confidence': confidence,
                'yolo_class': yolo_class,
                'crop': crop,
                'camera_source': camera_source
            }
            
            # Try to identify product
            detection = self._identify_product(
                detection_data,
                use_snapshot_memory=use_snapshot_memory,
                use_catalog_search=use_catalog_search,
                return_all_candidates=return_all_candidates
            )
            
            if detection:
                detections.append(detection)
            
            # Try barcode reading
            if self.barcode_reader:
                barcode = self.barcode_reader.read_from_image(crop)
                if barcode:
                    # Look up in database
                    product = self._get_product_by_barcode(barcode)
                    if product:
                        detection = Detection(
                            product_id=product['id'],
                            product_name=product['name'],
                            confidence=max(confidence, 0.95),
                            detection_source='barcode',
                            bbox=(x1, y1, x2, y2),
                            yolo_class=yolo_class,
                            barcode=barcode
                        )
                        detections.append(detection)
        
        return detections
    
    def _yolo_detect(self, frame: np.ndarray) -> List[Dict]:
        """
        YOLO detection step
        Returns list of detections
        """
        try:
            results = self.yolo(frame, conf=self.yolo_confidence_threshold, verbose=False)
            
            detections = []
            for result in results:
                if result.boxes is None:
                    continue
                
                for box in result.boxes:
                    conf = float(box.conf[0])
                    if conf < self.yolo_confidence_threshold:
                        continue
                    
                    # Normalize bbox
                    x1, y1, x2, y2 = map(int, box.xyxy[0])
                    
                    cls_id = int(box.cls[0])
                    cls_name = result.names[cls_id]
                    
                    detections.append({
                        'bbox': (x1, y1, x2, y2),
                        'confidence': conf,
                        'class_name': cls_name,
                        'class_id': cls_id
                    })
            
            logger.debug(f"YOLO found {len(detections)} objects")
            return detections
            
        except Exception as e:
            logger.error(f"YOLO detection error: {e}")
            return []
    
    def _identify_product(self,
                         detection_data: Dict,
                         use_snapshot_memory: bool = True,
                         use_catalog_search: bool = True,
                         return_all_candidates: bool = False) -> Optional[Detection]:
        """
        Priority-based identification:
        1. Snapshot Memory (recent snapshots with embeddings)
        2. Catalog Search (FAISS similarity)
        3. Unknown product tracking
        """
        
        crop = detection_data['crop']
        bbox = detection_data['bbox']
        yolo_conf = detection_data['confidence']
        yolo_class = detection_data['yolo_class']
        
        candidates = []
        
        # Step 2: Check snapshot memory
        if use_snapshot_memory and self.embeddings_manager:
            snapshot_matches = self.embeddings_manager.search_snapshot_memory(
                crop, k=3
            )
            
            for snapshot_id, similarity, product_id in snapshot_matches:
                if similarity >= self.snapshot_similarity_threshold:
                    product = self._get_product(product_id)
                    if product:
                        candidates.append({
                            'source': 'snapshot_memory',
                            'product_id': product_id,
                            'product_name': product['name'],
                            'confidence': similarity,
                            'snapshot_id': snapshot_id
                        })
                        logger.debug(f"Snapshot memory match: {product['name']} ({similarity:.3f})")
        
        # Step 3: Catalog search
        if use_catalog_search and self.embeddings_manager:
            similar_products = self.embeddings_manager.search_similar_products(
                crop, k=5
            )
            
            for result in similar_products:
                if result.similarity_score >= self.catalog_similarity_threshold:
                    product = self._get_product(result.product_id)
                    if product:
                        candidates.append({
                            'source': 'catalog',
                            'product_id': result.product_id,
                            'product_name': product['name'],
                            'confidence': result.similarity_score
                        })
                        logger.debug(f"Catalog match: {product['name']} ({result.similarity_score:.3f})")
        
        # Select best candidate
        if candidates:
            # Sort by confidence
            best = sorted(candidates, key=lambda x: x['confidence'], reverse=True)[0]
            
            detection = Detection(
                product_id=best['product_id'],
                product_name=best['product_name'],
                confidence=best['confidence'],
                detection_source=best['source'],
                bbox=bbox,
                yolo_class=yolo_class,
                snapshot_id=best.get('snapshot_id')
            )
            
            # Save snapshot for auto-learning
            if self.snapshot_manager:
                from snapshot_manager import create_snapshot_from_detection
                metadata = create_snapshot_from_detection(
                    crop,
                    {
                        'product_id': best['product_id'],
                        'class_name': yolo_class,
                        'barcode': None,
                        'confidence': best['confidence']
                    },
                    camera_source=detection_data['camera_source']
                )
                snapshot_id = self.snapshot_manager.save_snapshot(crop, metadata)
                detection.snapshot_id = snapshot_id
            
            return detection
        
        # Unknown product
        logger.warning(f"Unknown product detected: {yolo_class}")
        return self._handle_unknown_product(crop, yolo_class, yolo_conf)
    
    def _handle_unknown_product(self, 
                               frame: np.ndarray,
                               yolo_class: str,
                               confidence: float) -> Detection:
        """
        Handle unknown products
        Save for manual review and future training
        """
        try:
            # Save snapshot
            if self.snapshot_manager:
                from snapshot_manager import FrameMetadata
                metadata = FrameMetadata(
                    yolo_class=yolo_class,
                    confidence=confidence,
                    camera_source='webcam'
                )
                
                # Get embedding if available
                embedding = None
                if self.embeddings_manager:
                    embedding = self.embeddings_manager.encode_image(frame)
                
                snapshot_id = self.snapshot_manager.save_snapshot(frame, metadata, embedding)
                
                # Track as unknown
                conn = sqlite3.connect(self.db_path)
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT OR IGNORE INTO unknown_products 
                    (sample_frame_id, embedding, confidence, last_seen, status)
                    VALUES (?, ?, ?, ?, 'pending')
                """, (
                    snapshot_id,
                    embedding.tobytes() if embedding is not None else None,
                    confidence,
                    datetime.utcnow()
                ))
                
                conn.commit()
                conn.close()
                
                logger.info(f"Unknown product recorded: {yolo_class}")
        
        except Exception as e:
            logger.error(f"Error handling unknown product: {e}")
        
        return Detection(
            product_id=-1,
            product_name=f"Unknown: {yolo_class}",
            confidence=confidence,
            detection_source='unknown',
            bbox=(0, 0, 0, 0),
            yolo_class=yolo_class
        )
    
    def _get_product_by_barcode(self, barcode: str) -> Optional[Dict]:
        """Look up product by barcode"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT id, name FROM products WHERE barcode = ?
            """, (barcode,))
            
            row = cursor.fetchone()
            conn.close()
            
            if row:
                return {'id': row[0], 'name': row[1]}
            
        except Exception as e:
            logger.error(f"Error looking up barcode: {e}")
        
        return None
    
    def _get_product(self, product_id: int) -> Optional[Dict]:
        """Get product by ID"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT id, name, category FROM products WHERE id = ?
            """, (product_id,))
            
            row = cursor.fetchone()
            conn.close()
            
            if row:
                return {'id': row[0], 'name': row[1], 'category': row[2]}
            
        except Exception as e:
            logger.error(f"Error getting product: {e}")
        
        return None
    
    def update_confidence_thresholds(self,
                                    yolo: float = None,
                                    snapshot_memory: float = None,
                                    catalog: float = None):
        """Tune confidence thresholds"""
        if yolo is not None:
            self.yolo_confidence_threshold = yolo
        if snapshot_memory is not None:
            self.snapshot_similarity_threshold = snapshot_memory
        if catalog is not None:
            self.catalog_similarity_threshold = catalog
        
        logger.info(f"Updated thresholds - YOLO: {self.yolo_confidence_threshold}, "
                   f"Snapshot: {self.snapshot_similarity_threshold}, "
                   f"Catalog: {self.catalog_similarity_threshold}")
    
    def get_statistics(self) -> Dict:
        """Get detection statistics"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("SELECT COUNT(*) FROM snapshot_frames")
            total_snapshots = cursor.fetchone()[0]
            
            cursor.execute("""
                SELECT COUNT(*) FROM snapshot_frames 
                WHERE detection_source = 'yolo'
            """)
            yolo_detections = cursor.fetchone()[0]
            
            cursor.execute("""
                SELECT COUNT(*) FROM unknown_products
                WHERE status = 'pending'
            """)
            pending_unknowns = cursor.fetchone()[0]
            
            conn.close()
            
            return {
                'total_snapshots': total_snapshots,
                'yolo_detections': yolo_detections,
                'pending_unknowns': pending_unknowns,
                'yolo_threshold': self.yolo_confidence_threshold,
                'snapshot_threshold': self.snapshot_similarity_threshold,
                'catalog_threshold': self.catalog_similarity_threshold
            }
            
        except Exception as e:
            logger.error(f"Error getting statistics: {e}")
            return {}
