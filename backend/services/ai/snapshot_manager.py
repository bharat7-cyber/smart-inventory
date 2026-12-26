"""
Snapshot Memory Manager
Handles frame capture, storage, quality assessment, and auto-learning
"""

import cv2
import numpy as np
import sqlite3
import io
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Tuple, List, Dict
import threading
import queue
from dataclasses import dataclass
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class FrameMetadata:
    product_id: Optional[int] = None
    yolo_class: Optional[str] = None
    barcode: Optional[str] = None
    confidence: float = 0.0
    camera_source: str = 'webcam'
    quality_score: float = 0.0


class QualityAssessment:
    """Assess frame quality for training data"""
    
    @staticmethod
    def calculate_blur_score(frame: np.ndarray) -> float:
        """Laplacian variance - lower = more blurred"""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        laplacian_var = cv2.Laplacian(gray, cv2.CV_64F).var()
        # Normalize to 0-1, threshold around 100
        return min(1.0, max(0.0, laplacian_var / 500))
    
    @staticmethod
    def calculate_brightness_score(frame: np.ndarray) -> float:
        """Check if frame is properly exposed"""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        mean_brightness = np.mean(gray)
        # Ideal range 80-200
        if 80 <= mean_brightness <= 200:
            return 1.0
        elif 40 <= mean_brightness <= 220:
            return 0.7
        else:
            return 0.3
    
    @staticmethod
    def calculate_contrast_score(frame: np.ndarray) -> float:
        """Measure frame contrast"""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        contrast = np.std(gray)
        # Good contrast typically 20-60
        if 20 <= contrast <= 60:
            return 1.0
        elif 10 <= contrast <= 80:
            return 0.7
        else:
            return 0.3
    
    @staticmethod
    def get_quality_score(frame: np.ndarray, 
                         blur_weight=0.4, 
                         brightness_weight=0.3, 
                         contrast_weight=0.3) -> float:
        """Weighted quality score 0-1"""
        blur = QualityAssessment.calculate_blur_score(frame)
        brightness = QualityAssessment.calculate_brightness_score(frame)
        contrast = QualityAssessment.calculate_contrast_score(frame)
        
        score = (blur * blur_weight + 
                brightness * brightness_weight + 
                contrast * contrast_weight)
        return score


class SnapshotManager:
    """Manage snapshot storage and retrieval"""
    
    def __init__(self, db_path: str, snapshot_storage_path: str = './snapshots'):
        self.db_path = db_path
        self.snapshot_dir = Path(snapshot_storage_path)
        self.snapshot_dir.mkdir(exist_ok=True)
        
        # Separate directories for organized storage
        self.raw_snapshots_dir = self.snapshot_dir / 'raw'
        self.embeddings_dir = self.snapshot_dir / 'embeddings'
        self.debug_dir = self.snapshot_dir / 'debug'
        
        for d in [self.raw_snapshots_dir, self.embeddings_dir, self.debug_dir]:
            d.mkdir(exist_ok=True)
        
        # Queue for async frame processing
        self.frame_queue = queue.Queue(maxsize=100)
        self.processing_thread = threading.Thread(target=self._process_queue, daemon=True)
        self.processing_thread.start()
        
        logger.info(f"SnapshotManager initialized at {self.snapshot_dir}")
    
    def save_snapshot(self, 
                     frame: np.ndarray,
                     metadata: FrameMetadata,
                     embedding: Optional[np.ndarray] = None) -> int:
        """
        Save frame and metadata to database
        Returns snapshot_id
        """
        # Compress frame as JPEG
        success, encoded = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not success:
            logger.error("Failed to encode frame")
            return -1
        
        frame_bytes = encoded.tobytes()
        embedding_bytes = None
        if embedding is not None:
            embedding_bytes = embedding.astype(np.float32).tobytes()
        
        # Calculate quality score
        quality_score = QualityAssessment.get_quality_score(frame)
        
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO snapshot_frames (
                    product_id, frame_data, embedding, confidence,
                    yolo_class, barcode, timestamp, camera_source,
                    quality_score, is_labeled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                metadata.product_id,
                frame_bytes,
                embedding_bytes,
                metadata.confidence,
                metadata.yolo_class,
                metadata.barcode,
                datetime.utcnow(),
                metadata.camera_source,
                quality_score,
                metadata.product_id is not None  # Labeled if we know the product
            ))
            
            snapshot_id = cursor.lastrowid
            conn.commit()
            conn.close()
            
            # Update product metadata
            if metadata.product_id:
                self._update_product_metadata(metadata.product_id, quality_score)
            
            logger.debug(f"Saved snapshot {snapshot_id} for product {metadata.product_id}")
            return snapshot_id
            
        except Exception as e:
            logger.error(f"Error saving snapshot: {e}")
            return -1
    
    def get_snapshot(self, snapshot_id: int) -> Optional[Tuple[np.ndarray, FrameMetadata]]:
        """Retrieve frame and metadata by ID"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT frame_data, product_id, yolo_class, barcode, 
                       confidence, camera_source, quality_score
                FROM snapshot_frames WHERE id = ?
            """, (snapshot_id,))
            
            row = cursor.fetchone()
            conn.close()
            
            if not row:
                return None
            
            frame_bytes, product_id, yolo_class, barcode, conf, camera, quality = row
            frame = cv2.imdecode(np.frombuffer(frame_bytes, np.uint8), cv2.IMREAD_COLOR)
            
            metadata = FrameMetadata(
                product_id=product_id,
                yolo_class=yolo_class,
                barcode=barcode,
                confidence=conf,
                camera_source=camera,
                quality_score=quality
            )
            
            return frame, metadata
            
        except Exception as e:
            logger.error(f"Error retrieving snapshot: {e}")
            return None
    
    def get_recent_snapshots(self, 
                            product_id: Optional[int] = None,
                            hours: int = 24,
                            limit: int = 100,
                            min_quality: float = 0.5) -> List[int]:
        """Get recent high-quality snapshots"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cutoff = datetime.utcnow() - timedelta(hours=hours)
            
            if product_id:
                cursor.execute("""
                    SELECT id FROM snapshot_frames
                    WHERE product_id = ? AND timestamp > ? 
                          AND quality_score > ?
                    ORDER BY quality_score DESC, timestamp DESC
                    LIMIT ?
                """, (product_id, cutoff, min_quality, limit))
            else:
                cursor.execute("""
                    SELECT id FROM snapshot_frames
                    WHERE timestamp > ? AND quality_score > ?
                    ORDER BY quality_score DESC, timestamp DESC
                    LIMIT ?
                """, (cutoff, min_quality, limit))
            
            snapshot_ids = [row[0] for row in cursor.fetchall()]
            conn.close()
            return snapshot_ids
            
        except Exception as e:
            logger.error(f"Error fetching snapshots: {e}")
            return []
    
    def get_unlabeled_snapshots(self, limit: int = 100) -> List[int]:
        """Get unlabeled snapshots for training"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT id FROM snapshot_frames
                WHERE is_labeled = FALSE
                ORDER BY quality_score DESC, timestamp DESC
                LIMIT ?
            """, (limit,))
            
            snapshot_ids = [row[0] for row in cursor.fetchall()]
            conn.close()
            return snapshot_ids
            
        except Exception as e:
            logger.error(f"Error fetching unlabeled snapshots: {e}")
            return []
    
    def mark_snapshot_labeled(self, snapshot_id: int, product_id: int):
        """Mark snapshot as labeled and update metadata"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                UPDATE snapshot_frames
                SET is_labeled = TRUE, product_id = ?
                WHERE id = ?
            """, (product_id, snapshot_id))
            
            conn.commit()
            conn.close()
            
            self._update_product_metadata(product_id)
            
        except Exception as e:
            logger.error(f"Error marking snapshot labeled: {e}")
    
    def _update_product_metadata(self, product_id: int, quality_score: float = None):
        """Update product snapshot count and last seen"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            if quality_score is not None:
                cursor.execute("""
                    UPDATE products
                    SET last_seen = ?, 
                        snapshot_count = snapshot_count + 1,
                        detection_count = detection_count + 1
                    WHERE id = ?
                """, (datetime.utcnow(), product_id))
            else:
                cursor.execute("""
                    UPDATE products
                    SET last_seen = ?,
                        snapshot_count = (
                            SELECT COUNT(*) FROM snapshot_frames 
                            WHERE product_id = ?
                        )
                    WHERE id = ?
                """, (datetime.utcnow(), product_id, product_id))
            
            conn.commit()
            conn.close()
            
        except Exception as e:
            logger.error(f"Error updating product metadata: {e}")
    
    def prune_old_snapshots(self, days: int = 30):
        """Remove snapshots older than specified days to save space"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cutoff = datetime.utcnow() - timedelta(days=days)
            
            # Keep at least one snapshot per product
            cursor.execute("""
                DELETE FROM snapshot_frames
                WHERE timestamp < ? AND id NOT IN (
                    SELECT MAX(id) FROM snapshot_frames 
                    WHERE product_id IS NOT NULL
                    GROUP BY product_id
                )
            """, (cutoff,))
            
            deleted = cursor.rowcount
            conn.commit()
            conn.close()
            
            logger.info(f"Pruned {deleted} old snapshots")
            
        except Exception as e:
            logger.error(f"Error pruning snapshots: {e}")
    
    def _process_queue(self):
        """Background thread for async frame processing"""
        while True:
            try:
                frame, metadata, embedding = self.frame_queue.get(timeout=1)
                self.save_snapshot(frame, metadata, embedding)
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"Error in frame queue processing: {e}")
    
    def queue_snapshot_async(self, 
                            frame: np.ndarray,
                            metadata: FrameMetadata,
                            embedding: Optional[np.ndarray] = None):
        """Queue frame for async processing"""
        try:
            self.frame_queue.put_nowait((frame, metadata, embedding))
        except queue.Full:
            logger.warning("Snapshot queue full, dropping frame")
    
    def get_statistics(self) -> Dict:
        """Get storage statistics"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("SELECT COUNT(*) FROM snapshot_frames")
            total_snapshots = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) FROM snapshot_frames WHERE is_labeled = TRUE")
            labeled_snapshots = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) FROM snapshot_frames WHERE is_labeled = FALSE")
            unlabeled_snapshots = cursor.fetchone()[0]
            
            cursor.execute("""
                SELECT AVG(quality_score) FROM snapshot_frames
            """)
            avg_quality = cursor.fetchone()[0] or 0.0
            
            conn.close()
            
            return {
                'total_snapshots': total_snapshots,
                'labeled_snapshots': labeled_snapshots,
                'unlabeled_snapshots': unlabeled_snapshots,
                'average_quality': round(avg_quality, 3),
                'storage_path': str(self.snapshot_dir),
                'estimated_size_gb': (total_snapshots * 50) / 1024 / 1024 / 1024  # ~50KB per JPEG
            }
            
        except Exception as e:
            logger.error(f"Error getting statistics: {e}")
            return {}


# Helper function for integration
def create_snapshot_from_detection(frame: np.ndarray,
                                   detection: Dict,
                                   camera_source: str = 'webcam') -> FrameMetadata:
    """Create FrameMetadata from YOLO detection"""
    return FrameMetadata(
        product_id=detection.get('product_id'),
        yolo_class=detection.get('class_name'),
        barcode=detection.get('barcode'),
        confidence=detection.get('confidence', 0.0),
        camera_source=camera_source,
        quality_score=QualityAssessment.get_quality_score(frame)
    )


snapshot_manager = SnapshotManager(
    db_path="smart_inventory.db",
    snapshot_storage_path="./snapshots"
)