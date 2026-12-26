"""
Auto-Learning System
Learns from snapshots without YOLO retraining
"""

import sqlite3
import numpy as np
import logging
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
from collections import defaultdict
import threading

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class AutoLearningEngine:
    """
    Learn from snapshot memory without retraining YOLO
    Uses embeddings to improve product recognition
    """
    
    def __init__(self, 
                 db_path: str,
                 snapshot_manager=None,
                 embeddings_manager=None):
        self.db_path = db_path
        self.snapshot_manager = snapshot_manager
        self.embeddings_manager = embeddings_manager
        
        self.learning_thread = None
        self.learning_active = False
    
    def start_learning_loop(self, interval_seconds: int = 300):
        """
        Start background learning process
        Runs every interval_seconds
        """
        self.learning_active = True
        self.learning_thread = threading.Thread(
            target=self._learning_loop,
            args=(interval_seconds,),
            daemon=True
        )
        self.learning_thread.start()
        logger.info(f"Auto-learning started (interval: {interval_seconds}s)")
    
    def stop_learning(self):
        """Stop background learning"""
        self.learning_active = False
        if self.learning_thread:
            self.learning_thread.join(timeout=5)
        logger.info("Auto-learning stopped")
    
    def _learning_loop(self, interval: int):
        """Background learning loop"""
        while self.learning_active:
            try:
                # 1. Update embeddings from new snapshots
                self._update_embeddings_from_snapshots()
                
                # 2. Rebuild indices with new data
                self._rebuild_indices_incrementally()
                
                # 3. Validate unknown products
                self._validate_unknown_products()
                
                # 4. Prune old data
                self._prune_old_snapshots()
                
                threading.Event().wait(interval)
                
            except Exception as e:
                logger.error(f"Learning loop error: {e}")
                threading.Event().wait(5)
    
    def _update_embeddings_from_snapshots(self):
        """
        Generate embeddings for product catalog from snapshots
        Called during auto-learning
        """
        if not self.embeddings_manager or not self.snapshot_manager:
            return
        
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Find products without embeddings that have snapshots
            cursor.execute("""
                SELECT DISTINCT p.id, p.name
                FROM products p
                WHERE p.has_embedding = FALSE
                  AND EXISTS (
                    SELECT 1 FROM snapshot_frames sf
                    WHERE sf.product_id = p.id AND sf.is_labeled = TRUE
                  )
                LIMIT 50
            """)
            
            products_needing_embeddings = cursor.fetchall()
            conn.close()
            
            for product_id, product_name in products_needing_embeddings:
                # Get best quality snapshot for this product
                snapshots = self.snapshot_manager.get_recent_snapshots(
                    product_id=product_id,
                    hours=720,  # Last 30 days
                    limit=3,
                    min_quality=0.6
                )
                
                if not snapshots:
                    continue
                
                # Use highest quality snapshot
                best_snapshot = snapshots[0]
                frame_data = self.snapshot_manager.get_snapshot(best_snapshot)
                
                if frame_data:
                    frame, metadata = frame_data
                    
                    # Generate embedding from snapshot
                    if self.embeddings_manager.add_product_embedding(
                        product_id=product_id,
                        product_name=product_name,
                        image=frame
                    ):
                        logger.info(f"Generated embedding for {product_name} from snapshot")
                        
        except Exception as e:
            logger.error(f"Error updating embeddings from snapshots: {e}")
    
    def _rebuild_indices_incrementally(self):
        """
        Rebuild FAISS indices with new embeddings
        Runs incrementally to avoid blocking
        """
        if not self.embeddings_manager:
            return
        
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Check if rebuild is needed
            cursor.execute("""
                SELECT COUNT(*) FROM product_embeddings 
                WHERE is_valid = TRUE
            """)
            total_embeddings = cursor.fetchone()[0]
            
            # Get current index size
            index_stats = self.embeddings_manager.get_index_stats()
            catalog_size = index_stats.get('catalog_index_size', 0)
            
            conn.close()
            
            # Rebuild if more than 10% new embeddings
            if total_embeddings > catalog_size * 1.1:
                logger.info(f"Rebuilding catalog index ({catalog_size} -> {total_embeddings})")
                self.embeddings_manager.rebuild_catalog_index()
                
                # Also rebuild snapshot index
                self.embeddings_manager.rebuild_snapshot_index()
                logger.info("Indices rebuilt")
                
        except Exception as e:
            logger.error(f"Error rebuilding indices: {e}")
    
    def _validate_unknown_products(self):
        """
        Cluster similar unknown products
        Suggest grouping for labeling
        """
        try:
            if not self.embeddings_manager:
                return
            
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Get pending unknowns with embeddings
            cursor.execute("""
                SELECT id, sample_frame_id, embedding, occurrence_count
                FROM unknown_products
                WHERE status = 'pending' AND embedding IS NOT NULL
                ORDER BY occurrence_count DESC
                LIMIT 100
            """)
            
            unknowns = cursor.fetchall()
            
            if len(unknowns) < 2:
                conn.close()
                return
            
            # Find clusters of similar unknowns
            clusters = self._cluster_embeddings([u[2] for u in unknowns])
            
            # Mark similar unknowns as a group
            for cluster_id, indices in enumerate(clusters):
                if len(indices) > 1:
                    unknown_ids = [unknowns[i][0] for i in indices]
                    
                    # Update all but first as "needs_review"
                    for unknown_id in unknown_ids[1:]:
                        cursor.execute("""
                            UPDATE unknown_products
                            SET status = 'needs_review'
                            WHERE id = ?
                        """, (unknown_id,))
                    
                    logger.info(f"Grouped {len(unknown_ids)} similar unknown products")
            
            conn.commit()
            conn.close()
            
        except Exception as e:
            logger.error(f"Error validating unknowns: {e}")
    
    def _cluster_embeddings(self, embeddings: List[bytes], 
                           threshold: float = 0.85) -> List[List[int]]:
        """
        Simple clustering of embeddings
        Returns list of cluster indices
        """
        if not embeddings:
            return []
        
        # Convert bytes to numpy arrays
        emb_arrays = [np.frombuffer(e, dtype=np.float32) for e in embeddings]
        
        clusters = []
        used = set()
        
        for i, emb1 in enumerate(emb_arrays):
            if i in used:
                continue
            
            cluster = [i]
            used.add(i)
            
            for j, emb2 in enumerate(emb_arrays[i+1:], start=i+1):
                if j in used:
                    continue
                
                # Cosine similarity
                sim = np.dot(emb1, emb2) / (np.linalg.norm(emb1) * np.linalg.norm(emb2) + 1e-8)
                
                if sim > threshold:
                    cluster.append(j)
                    used.add(j)
            
            if len(cluster) > 0:
                clusters.append(cluster)
        
        return clusters
    
    def _prune_old_snapshots(self):
        """Remove old snapshots to manage storage"""
        if not self.snapshot_manager:
            return
        
        try:
            # Keep last 30 days
            self.snapshot_manager.prune_old_snapshots(days=30)
            
        except Exception as e:
            logger.error(f"Error pruning snapshots: {e}")
    
    def get_learning_status(self) -> Dict:
        """Get current learning status"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT COUNT(*) FROM product_embeddings WHERE is_valid = TRUE
            """)
            products_with_embeddings = cursor.fetchone()[0]
            
            cursor.execute("""
                SELECT COUNT(*) FROM snapshot_frames WHERE is_labeled = TRUE
            """)
            labeled_snapshots = cursor.fetchone()[0]
            
            cursor.execute("""
                SELECT COUNT(*) FROM unknown_products 
                WHERE status = 'pending'
            """)
            pending_unknowns = cursor.fetchone()[0]
            
            conn.close()
            
            return {
                'learning_active': self.learning_active,
                'products_with_embeddings': products_with_embeddings,
                'labeled_snapshots': labeled_snapshots,
                'pending_unknowns': pending_unknowns
            }
            
        except Exception as e:
            logger.error(f"Error getting learning status: {e}")
            return {}


class InvoiceVerifier:
    """
    Automatic invoice verification
    Counts products and compares to invoice quantities
    """
    
    def __init__(self,
                 db_path: str,
                 detection_pipeline=None,
                 snapshot_manager=None):
        self.db_path = db_path
        self.detection_pipeline = detection_pipeline
        self.snapshot_manager = snapshot_manager
    
    def verify_invoice(self, 
                      invoice_id: str,
                      frames: List[np.ndarray],
                      camera_source: str = 'webcam') -> Dict:
        """
        Verify invoice by counting products in frames
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Get invoice items
            cursor.execute("""
                SELECT id, product_id, expected_quantity
                FROM invoice_items
                WHERE invoice_id = ?
            """, (invoice_id,))
            
            invoice_items = cursor.fetchall()
            conn.close()
            
            # Count detections by product
            product_counts = defaultdict(int)
            all_snapshots = []
            
            for frame in frames:
                if self.detection_pipeline:
                    detections = self.detection_pipeline.detect(
                        frame,
                        camera_source=camera_source
                    )
                    
                    for detection in detections:
                        if detection.product_id > 0:
                            product_counts[detection.product_id] += 1
                            if detection.snapshot_id:
                                all_snapshots.append(detection.snapshot_id)
            
            # Verify each item
            verification_results = []
            
            for invoice_item_id, product_id, expected_qty in invoice_items:
                counted_qty = product_counts.get(product_id, 0)
                
                # Calculate confidence based on count match
                if expected_qty > 0:
                    count_accuracy = counted_qty / expected_qty
                    confidence = min(1.0, count_accuracy)
                else:
                    confidence = 1.0 if counted_qty == 0 else 0.0
                
                verified = abs(counted_qty - expected_qty) <= 2  # Allow 2 unit variance
                
                # Update database
                self._update_invoice_item(
                    invoice_item_id,
                    counted_qty,
                    confidence,
                    all_snapshots,
                    verified
                )
                
                verification_results.append({
                    'invoice_item_id': invoice_item_id,
                    'product_id': product_id,
                    'expected': expected_qty,
                    'counted': counted_qty,
                    'verified': verified,
                    'confidence': confidence,
                    'variance': abs(counted_qty - expected_qty)
                })
            
            # Calculate overall verification
            total_items = len(verification_results)
            verified_items = sum(1 for r in verification_results if r['verified'])
            overall_accuracy = verified_items / total_items if total_items > 0 else 0
            
            return {
                'invoice_id': invoice_id,
                'total_items': total_items,
                'verified_items': verified_items,
                'overall_accuracy': overall_accuracy,
                'items': verification_results,
                'status': 'verified' if overall_accuracy >= 0.9 else 'needs_review'
            }
            
        except Exception as e:
            logger.error(f"Error verifying invoice: {e}")
            return {'error': str(e)}
    
    def _update_invoice_item(self,
                            invoice_item_id: int,
                            counted_qty: int,
                            confidence: float,
                            snapshot_ids: List[int],
                            verified: bool):
        """Update invoice item with verification results"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            import json
            
            cursor.execute("""
                UPDATE invoice_items
                SET counted_quantity = ?,
                    confidence_score = ?,
                    snapshot_ids = ?,
                    verified = ?,
                    verification_timestamp = ?
                WHERE id = ?
            """, (
                counted_qty,
                confidence,
                json.dumps(snapshot_ids),
                verified,
                datetime.utcnow(),
                invoice_item_id
            ))
            
            conn.commit()
            conn.close()
            
        except Exception as e:
            logger.error(f"Error updating invoice item: {e}")
    
    def get_verification_report(self, invoice_id: str) -> Dict:
        """Get detailed verification report for invoice"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT 
                    ii.product_id,
                    p.name,
                    ii.expected_quantity,
                    ii.counted_quantity,
                    ii.confidence_score,
                    ii.verified,
                    ii.barcode_verified
                FROM invoice_items ii
                LEFT JOIN products p ON ii.product_id = p.id
                WHERE ii.invoice_id = ?
                ORDER BY ii.product_id
            """, (invoice_id,))
            
            items = cursor.fetchall()
            conn.close()
            
            report = {
                'invoice_id': invoice_id,
                'items': [],
                'summary': {}
            }
            
            total_expected = 0
            total_counted = 0
            total_verified = 0
            
            for product_id, name, expected, counted, confidence, verified, barcode_verified in items:
                total_expected += expected or 0
                total_counted += counted or 0
                if verified:
                    total_verified += 1
                
                report['items'].append({
                    'product_id': product_id,
                    'product_name': name,
                    'expected_quantity': expected,
                    'counted_quantity': counted,
                    'confidence': round(confidence, 3),
                    'verified': verified,
                    'barcode_verified': barcode_verified,
                    'variance': (counted or 0) - (expected or 0)
                })
            
            num_items = len(items)
            report['summary'] = {
                'total_items': num_items,
                'verified_items': total_verified,
                'verification_rate': total_verified / num_items if num_items > 0 else 0,
                'total_expected': total_expected,
                'total_counted': total_counted,
                'total_variance': total_counted - total_expected
            }
            
            return report
            
        except Exception as e:
            logger.error(f"Error getting verification report: {e}")
            return {}


import numpy as np
