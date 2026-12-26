"""
CLIP Embeddings + FAISS Index Manager
Handles product embeddings for similarity-based recognition
"""
import cv2
import torch
import numpy as np
import sqlite3
import faiss
import pickle
import logging
from pathlib import Path
from typing import List, Tuple, Optional, Dict
from datetime import datetime
import threading
from dataclasses import dataclass, field

# Auto-download model
try:
    from transformers import CLIPProcessor, CLIPModel
    MODEL_NAME = "openai/clip-vit-base-patch32"
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Loading CLIP model on {device}...")
    clip_model = CLIPModel.from_pretrained(MODEL_NAME).to(device)
    clip_processor = CLIPProcessor.from_pretrained(MODEL_NAME)
    CLIP_DIM = 512
except ImportError:
    raise ImportError("Install: pip install transformers torch faiss-cpu pillow")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ── Gap 2b constant ────────────────────────────────────────────────────────────
# Minimum quality_score required for a snapshot frame to be included in the
# FAISS snapshot index.  Mirrors the default used in
# SnapshotManager.get_recent_snapshots so the two subsystems are consistent.
# Frames below this floor are stored for audit purposes but never enter the
# similarity index, preventing blurry / low-contrast auto-learned frames from
# producing false-positive matches at query time.
_SNAPSHOT_MIN_QUALITY = 0.55
# ──────────────────────────────────────────────────────────────────────────────


@dataclass
class SimilarProduct:
    product_id: int
    similarity_score: float
    product_name: str = ""
    distance: float = 0.0


class EmbeddingsManager:
    """Manage CLIP embeddings and FAISS indices"""

    def __init__(self, db_path: str, index_path: str = './embeddings_index'):
        self.db_path = db_path
        self.index_dir = Path(index_path)
        self.index_dir.mkdir(exist_ok=True)

        self.catalog_index_path = self.index_dir / 'catalog_faiss.index'
        self.catalog_map_path = self.index_dir / 'catalog_product_map.pkl'
        self.snapshot_index_path = self.index_dir / 'snapshot_faiss.index'
        self.snapshot_map_path = self.index_dir / 'snapshot_product_map.pkl'

        self.catalog_index: Optional[faiss.Index] = None
        self.catalog_id_map: Optional[np.ndarray] = None
        self.snapshot_index: Optional[faiss.Index] = None
        self.snapshot_id_map: Optional[np.ndarray] = None

        self.lock = threading.RLock()

        self._load_indices()
        logger.info(f"EmbeddingsManager initialized at {self.index_dir}")

    # ------------------------------------------------------------------
    # Core encoding
    # ------------------------------------------------------------------

    def encode_image(self, image: np.ndarray) -> np.ndarray:

        try:
            from PIL import Image

            if isinstance(image, np.ndarray):
                rgb_img = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                pil_image = Image.fromarray(rgb_img)

            else:
                pil_image = image

            with torch.no_grad():
                inputs = clip_processor(images=pil_image, return_tensors="pt").to(device)
                image_features = clip_model.get_image_features(**inputs)
                embedding = image_features.cpu().numpy().astype(np.float32)

            # L2-normalize so dot product == cosine similarity
            norm = np.linalg.norm(embedding) + 1e-8
            embedding = embedding / norm
            return embedding[0]

        except Exception as e:
            logger.error(f"Error encoding image: {e}")
            return np.zeros(CLIP_DIM, dtype=np.float32)

    def encode_text(self, text: str) -> np.ndarray:
        """Encode text to 512-dim CLIP embedding (L2-normalized)."""
        try:
            with torch.no_grad():
                inputs = clip_processor(text=[text], return_tensors="pt").to(device)
                text_features = clip_model.get_text_features(**inputs)
                embedding = text_features.cpu().numpy().astype(np.float32)

            norm = np.linalg.norm(embedding) + 1e-8
            embedding = embedding / norm
            return embedding[0]

        except Exception as e:
            logger.error(f"Error encoding text: {e}")
            return np.zeros(CLIP_DIM, dtype=np.float32)

    # ------------------------------------------------------------------
    # Catalog product embedding management
    # NOTE: uses the 'products' + 'product_embeddings' tables (catalog schema).
    #       The invoice verification pipeline uses a *separate* table
    #       'invoice_product_embeddings' managed by ProductEmbeddingService.
    # ------------------------------------------------------------------

    def add_product_embedding(self, product_id: int,
                              product_name: str = "",
                              product_description: str = "",
                              image: Optional[np.ndarray] = None) -> bool:
        """Add or update catalog product embedding (keyed by product_id)."""
        try:
            embedding: Optional[np.ndarray] = None

            if image is not None:
                embedding = self.encode_image(image)
            elif product_description:
                embedding = self.encode_text(product_description)
            elif product_name:
                embedding = self.encode_text(product_name)
            else:
                logger.warning(f"No data to embed for product {product_id}")
                return False

            embedding_bytes = embedding.astype(np.float32).tobytes()

            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()

            cursor.execute("""
                INSERT OR REPLACE INTO product_embeddings
                (product_id, embedding, model_version, created_at, is_valid)
                VALUES (?, ?, ?, ?, TRUE)
            """, (
                product_id,
                embedding_bytes,
                "clip-vit-base-patch32",
                datetime.utcnow().isoformat(),
            ))

            cursor.execute("""
                UPDATE products SET has_embedding = TRUE WHERE id = ?
            """, (product_id,))

            conn.commit()
            conn.close()

            logger.info(f"Added embedding for product {product_id}")
            return True

        except Exception as e:
            logger.error(f"Error adding product embedding: {e}")
            return False

    # ------------------------------------------------------------------
    # FAISS index management
    # ------------------------------------------------------------------

    def rebuild_catalog_index(self, min_quality: float = 0.6) -> bool:
        """Rebuild FAISS index from all catalog products with valid embeddings."""
        try:
            with self.lock:
                conn = sqlite3.connect(self.db_path)
                cursor = conn.cursor()

                cursor.execute("""
                    SELECT pe.product_id, pe.embedding, p.name
                    FROM product_embeddings pe
                    JOIN products p ON pe.product_id = p.id
                    WHERE pe.is_valid = TRUE
                    ORDER BY pe.product_id
                """)
                rows = cursor.fetchall()
                conn.close()

                if not rows:
                    logger.warning("No embeddings found for catalog index")
                    return False

                embeddings = []
                product_ids = []
                # Also build an id→name map and persist it alongside the FAISS map
                id_name_map: Dict[int, str] = {}

                for product_id, emb_bytes, name in rows:
                    emb = np.frombuffer(emb_bytes, dtype=np.float32).copy()
                    embeddings.append(emb)
                    product_ids.append(product_id)
                    id_name_map[product_id] = name or ""

                embeddings_arr = np.array(embeddings, dtype=np.float32)

                self.catalog_index = faiss.IndexFlatIP(CLIP_DIM)
                self.catalog_index.add(embeddings_arr)
                self.catalog_id_map = np.array(product_ids, dtype=np.int32)

                faiss.write_index(self.catalog_index, str(self.catalog_index_path))
                with open(self.catalog_map_path, 'wb') as f:
                    pickle.dump({
                        "id_map": self.catalog_id_map,
                        "id_name_map": id_name_map,
                    }, f)

                logger.info(f"Built catalog index with {len(product_ids)} products")
                return True

        except Exception as e:
            logger.error(f"Error rebuilding catalog index: {e}")
            return False

    def rebuild_snapshot_index(self, product_id: Optional[int] = None) -> bool:
        """
        Rebuild FAISS index from labeled snapshot frames.

        Gap 2b fix: only frames whose quality_score >= _SNAPSHOT_MIN_QUALITY
        are included.  Blurry / low-contrast auto-learned frames are stored
        in the DB for audit and labeling purposes but must not enter the
        similarity index, where they would pollute query results.
        """
        try:
            with self.lock:
                conn = sqlite3.connect(self.db_path)
                cursor = conn.cursor()

                if product_id:
                    # ── Gap 2b fix (product-scoped branch) ────────────────
                    cursor.execute("""
                        SELECT id, embedding, product_id
                        FROM snapshot_frames
                        WHERE embedding IS NOT NULL
                              AND is_labeled = TRUE
                              AND quality_score >= ?
                              AND product_id = ?
                        ORDER BY quality_score DESC
                        LIMIT 10000
                    """, (_SNAPSHOT_MIN_QUALITY, product_id))
                    # ──────────────────────────────────────────────────────
                else:
                    # ── Gap 2b fix (global branch) ─────────────────────────
                    cursor.execute("""
                        SELECT id, embedding, product_id
                        FROM snapshot_frames
                        WHERE embedding IS NOT NULL
                              AND is_labeled = TRUE
                              AND quality_score >= ?
                        ORDER BY quality_score DESC
                        LIMIT 50000
                    """, (_SNAPSHOT_MIN_QUALITY,))
                    # ──────────────────────────────────────────────────────

                rows = cursor.fetchall()
                conn.close()

                if not rows:
                    logger.warning("No labeled snapshots with embeddings above quality floor")
                    return False

                embeddings = []
                snapshot_ids = []

                for snap_id, emb_bytes, prod_id in rows:
                    emb = np.frombuffer(emb_bytes, dtype=np.float32).copy()
                    embeddings.append(emb)
                    snapshot_ids.append(snap_id)

                embeddings_arr = np.array(embeddings, dtype=np.float32)

                self.snapshot_index = faiss.IndexFlatIP(CLIP_DIM)
                self.snapshot_index.add(embeddings_arr)
                self.snapshot_id_map = np.array(snapshot_ids, dtype=np.int32)

                faiss.write_index(self.snapshot_index, str(self.snapshot_index_path))
                with open(self.snapshot_map_path, 'wb') as f:
                    pickle.dump(self.snapshot_id_map, f)

                logger.info(
                    f"Built snapshot index with {len(snapshot_ids)} snapshots "
                    f"(quality >= {_SNAPSHOT_MIN_QUALITY})"
                )
                return True

        except Exception as e:
            logger.error(f"Error rebuilding snapshot index: {e}")
            return False

    # ------------------------------------------------------------------
    # Similarity search
    # ------------------------------------------------------------------

    def search_similar_products(self, image: np.ndarray,
                                k: int = 5) -> List[SimilarProduct]:
        """
        Search catalog FAISS index for the top-k most similar products.
        Populates product_name on each result via the persisted id_name_map.
        """
        try:
            if self.catalog_index is None or self.catalog_id_map is None:
                logger.warning("Catalog FAISS index not built — call rebuild_catalog_index() first")
                return []

            query_emb = self.encode_image(image).reshape(1, -1).astype(np.float32)
            k_actual = min(k, self.catalog_index.ntotal)
            distances, indices = self.catalog_index.search(query_emb, k_actual)

            results: List[SimilarProduct] = []
            for idx, dist in zip(indices[0], distances[0]):
                if idx < 0:
                    continue
                product_id = int(self.catalog_id_map[idx])
                name = self._catalog_id_name_map.get(product_id, "")
                results.append(SimilarProduct(
                    product_id=product_id,
                    product_name=name,
                    similarity_score=min(1.0, float(dist)),
                    distance=float(dist),
                ))

            return results

        except Exception as e:
            logger.error(f"Error searching products: {e}")
            return []

    def search_snapshot_memory(self, image: np.ndarray,
                               k: int = 3) -> List[Tuple[int, float, int]]:
        """
        Search snapshot FAISS index.
        Returns list of (snapshot_id, similarity_score, product_id).
        Batches the product_id lookups to avoid N+1 DB queries.
        """
        try:
            if self.snapshot_index is None or self.snapshot_id_map is None:
                logger.warning("Snapshot FAISS index not built")
                return []

            query_emb = self.encode_image(image).reshape(1, -1).astype(np.float32)
            k_actual = min(k, self.snapshot_index.ntotal)
            distances, indices = self.snapshot_index.search(query_emb, k_actual)

            snapshot_ids = []
            scores: Dict[int, float] = {}
            for idx, dist in zip(indices[0], distances[0]):
                if idx >= 0:
                    sid = int(self.snapshot_id_map[idx])
                    snapshot_ids.append(sid)
                    scores[sid] = float(dist)

            if not snapshot_ids:
                return []

            # Single batched query instead of N+1
            placeholders = ",".join("?" * len(snapshot_ids))
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT id, product_id FROM snapshot_frames WHERE id IN ({placeholders})",
                snapshot_ids,
            )
            rows = cursor.fetchall()
            conn.close()

            results: List[Tuple[int, float, int]] = []
            for snap_id, product_id in rows:
                results.append((snap_id, scores.get(snap_id, 0.0), product_id))

            return results

        except Exception as e:
            logger.error(f"Error searching snapshot memory: {e}")
            return []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _load_indices(self):
        """Load FAISS indices and ID maps from disk. Handles missing map files gracefully."""
        self._catalog_id_name_map: Dict[int, str] = {}

        try:
            if self.catalog_index_path.exists() and self.catalog_map_path.exists():
                self.catalog_index = faiss.read_index(str(self.catalog_index_path))
                with open(self.catalog_map_path, 'rb') as f:
                    payload = pickle.load(f)

                # Support both old format (raw ndarray) and new format (dict with id_name_map)
                if isinstance(payload, dict):
                    self.catalog_id_map = payload["id_map"]
                    self._catalog_id_name_map = payload.get("id_name_map", {})
                else:
                    # Legacy: payload was just the ndarray
                    self.catalog_id_map = payload
                    self._catalog_id_name_map = {}

                logger.info(f"Loaded catalog index with {self.catalog_index.ntotal} products")
            elif self.catalog_index_path.exists() and not self.catalog_map_path.exists():
                logger.warning(
                    "Catalog FAISS index file found but map file is missing — "
                    "skipping index load. Call rebuild_catalog_index() to regenerate."
                )
        except Exception as e:
            logger.error(f"Error loading catalog index: {e}")

        try:
            if self.snapshot_index_path.exists() and self.snapshot_map_path.exists():
                self.snapshot_index = faiss.read_index(str(self.snapshot_index_path))
                with open(self.snapshot_map_path, 'rb') as f:
                    self.snapshot_id_map = pickle.load(f)
                logger.info(f"Loaded snapshot index with {self.snapshot_index.ntotal} snapshots")
            elif self.snapshot_index_path.exists() and not self.snapshot_map_path.exists():
                logger.warning(
                    "Snapshot FAISS index file found but map file is missing — skipping."
                )
        except Exception as e:
            logger.error(f"Error loading snapshot index: {e}")

    def get_index_stats(self) -> Dict:
        """Get current index statistics."""
        return {
            'catalog_index_size': self.catalog_index.ntotal if self.catalog_index else 0,
            'snapshot_index_size': self.snapshot_index.ntotal if self.snapshot_index else 0,
            'catalog_index_path': str(self.catalog_index_path),
            'snapshot_index_path': str(self.snapshot_index_path),
        }


# =====================================================
# Global Singleton Instance
# =====================================================

embeddings_manager = EmbeddingsManager(
    db_path="smart_inventory.db"
)
