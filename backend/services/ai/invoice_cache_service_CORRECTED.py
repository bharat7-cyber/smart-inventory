"""
services/ai/invoice_cache_service.py
Compiles and pre-caches CLIP embeddings from catalog, memory, and disk snapshots
upon invoice initialization workflows.

FIXES APPLIED:
- Issue #13: Sort snapshots by modification time instead of filename
- Issue #14: Apply timeout per HTTP request, not entire context
"""
import os
import sqlite3
import httpx
import cv2
import numpy as np
from pathlib import Path
from core.config import settings
from core.logger import logger
from services.ai.product_embedding_service import product_embedding_service


class InvoiceCacheService:

    def __init__(self, db_path: str = "smart_inventory.db"):
        self.db_path = db_path

    async def build_cache_for_invoice(self, items: list):
        """
        Iterates over all listed products in an invoice to aggregate reference images
        from product_catalog, product_memory, and historical local disk snapshots.

        Clears stale embeddings for each product before rebuilding so that repeated
        invoice activations do not cause unbounded table growth.
        """
        logger.info("Initializing automated visual confirmation cache generation pipeline...")

        for item_name in items:
            name_clean = item_name.strip()
            if not name_clean:
                continue

            # Wipe any previously cached embeddings for this product to start fresh
            product_embedding_service.clear_cache_for_product(name_clean)

            # 1. Gather from public/internal product_catalog (async HTTP downloads)
            await self._collect_catalog_images(name_clean)

            # 2. Gather from transaction memory history table
            self._collect_memory_images(name_clean)

            # 3. Gather from local snapshot crop files on disk
            self._collect_snapshot_images(name_clean)

            cached_count = len(product_embedding_service.get_embeddings_for_product(name_clean))
            logger.info(f"Cache built for '{name_clean}': {cached_count} reference embeddings stored.")

        logger.info("Invoice validation cache mapping successfully synchronized.")

    # ------------------------------------------------------------------
    # Private collectors
    # ------------------------------------------------------------------

    async def _collect_catalog_images(self, product_name: str):
        """
        Download catalog thumbnail images and generate embeddings.
        ISSUE #14: Apply timeout per HTTP request instead of entire context.
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            cur.execute("""
                SELECT image_url FROM product_catalog
                WHERE LOWER(sku_name) LIKE ? LIMIT 3
            """, (f"%{product_name.lower()}%",))
            rows = cur.fetchall()
            conn.close()

            if not rows:
                logger.debug(f"No catalog entries found for '{product_name}'")
                return

            # ISSUE #14: Use timeout=None for context (unlimited), but 5.0s per request
            async with httpx.AsyncClient() as client:
                for row in rows:
                    url = row[0]
                    if not url or not url.startswith("http"):
                        continue
                    try:
                        # Individual timeout per request instead of context-wide
                        resp = await client.get(url, timeout=5.0)
                        if resp.status_code == 200:
                            arr = np.asarray(bytearray(resp.content), dtype=np.uint8)
                            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                            if frame is not None:
                                product_embedding_service.generate_and_store(
                                    product_name=product_name,
                                    image_path=url,
                                    source="product_catalog",
                                    frame=frame,
                                )
                                logger.debug(f"Catalog image loaded for {product_name}: {url}")
                            else:
                                logger.warning(f"Could not decode catalog image from {url}")
                        else:
                            logger.warning(f"Catalog image HTTP {resp.status_code} for {url}")
                    except httpx.TimeoutException:
                        logger.warning(f"Timeout (5.0s) downloading catalog image {url}")
                    except httpx.HTTPError as http_err:
                        logger.warning(f"HTTP error downloading catalog image {url}: {http_err}")
                    except Exception as url_err:
                        logger.warning(f"Failed to download catalog thumbnail {url}: {url_err}")

        except Exception as e:
            logger.error(f"Catalog collection failure for '{product_name}': {e}")

    def _collect_memory_images(self, product_name: str):
        """Load product_memory images from disk and generate embeddings."""
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            cur.execute("""
                SELECT image_path FROM product_memory
                WHERE LOWER(product_name) LIKE ? ORDER BY id DESC LIMIT 5
            """, (f"%{product_name.lower()}%",))
            rows = cur.fetchall()
            conn.close()

            for row in rows:
                path = row[0]
                if path and os.path.exists(path):
                    try:
                        product_embedding_service.generate_and_store(
                            product_name=product_name,
                            image_path=path,
                            source="product_memory",
                        )
                        logger.debug(f"Memory image loaded for {product_name}: {path}")
                    except Exception as img_err:
                        logger.warning(f"Failed to load memory image {path}: {img_err}")
                else:
                    logger.debug(f"Memory image path not found on disk: {path}")

        except Exception as e:
            logger.error(f"Memory image collection failure for '{product_name}': {e}")

    def _collect_snapshot_images(self, product_name: str):
        """
        Scan historical snapshot directory and generate embeddings from .jpg crops.
        ISSUE #13: Sort by modification time (most recent) instead of filename.
        """
        try:
            safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in product_name)
            product_dir = Path(settings.SNAPSHOT_DIR) / safe_name

            if not (product_dir.exists() and product_dir.is_dir()):
                logger.debug(f"No snapshot directory found for '{product_name}' at {product_dir}")
                return

            # ISSUE #13: Sort by modification time (mtime) instead of name
            # This ensures we get the 5 most recently created snapshots, not 5 by filename order
            jpg_files = list(product_dir.glob("*.jpg"))
            
            if not jpg_files:
                logger.debug(f"No .jpg files found in {product_dir}")
                return
            
            # Sort by modification time (newest first)
            sorted_files = sorted(
                jpg_files,
                key=lambda p: p.stat().st_mtime,
                reverse=True
            )
            
            count = 0
            for file_path in sorted_files:
                if count >= 5:
                    break
                
                try:
                    product_embedding_service.generate_and_store(
                        product_name=product_name,
                        image_path=str(file_path),
                        source="existing_snapshots",
                    )
                    logger.debug(f"Snapshot loaded for {product_name}: {file_path.name}")
                    count += 1
                except Exception as snap_err:
                    logger.warning(f"Failed to load snapshot {file_path}: {snap_err}")
                    # Continue processing other snapshots

        except Exception as e:
            logger.error(f"Snapshot directory collection failure for '{product_name}': {e}")


invoice_cache_service = InvoiceCacheService()
