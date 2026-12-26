#!/usr/bin/env python3
"""
scripts/build_catalog_embeddings.py

One-shot CLI to embed every product in the local catalog DB into FAISS.

Usage:
    python scripts/build_catalog_embeddings.py [--db PATH] [--batch-size N] [--dry-run]

What it does:
    1. Reads every row from `product_catalog` (sku_name, image_url, description).
    2. For rows with an image_url: downloads the image and encodes with CLIP.
       Falls back to text encoding (description or name) if the download fails.
    3. Writes each embedding to `product_embeddings` in the DB via
       EmbeddingsManager.add_product_embedding().
    4. After all rows are processed, calls rebuild_catalog_index() to regenerate
       the FAISS index files.

Run this script once after first DB seed, and again after any bulk product import.
The FAISS index rebuild at the end takes 2-5 minutes for 55K products on CPU.
"""
from __future__ import annotations

import argparse
import io
import sqlite3
import time
from typing import Optional

import httpx
import numpy as np
from tqdm import tqdm

# Bootstrap project root on path so internal imports work when run from repo root
import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.ai.embeddings_manager import embeddings_manager
from core.logger import logger

_HTTP_TIMEOUT = 5.0
_USER_AGENT   = "SmartInventoryCatalogBuilder/1.0"


def fetch_image_embedding(image_url: str) -> Optional[np.ndarray]:
    """Download image from URL and return CLIP embedding, or None on failure."""
    try:
        with httpx.Client(timeout=_HTTP_TIMEOUT, headers={"User-Agent": _USER_AGENT}) as client:
            r = client.get(image_url)
            if r.status_code != 200 or not r.content:
                return None

        from PIL import Image as PILImage
        import cv2

        pil = PILImage.open(io.BytesIO(r.content)).convert("RGB")
        img = np.array(pil)[:, :, ::-1]   # RGB → BGR
        emb = embeddings_manager.encode_image(img)
        return emb if not np.all(emb == 0) else None
    except Exception as exc:
        logger.debug(f"Image fetch failed ({image_url}): {exc}")
        return None


def main():
    parser = argparse.ArgumentParser(description="Build CLIP embeddings for the product catalog.")
    parser.add_argument("--db", default="smart_inventory.db", help="SQLite DB path")
    parser.add_argument("--batch-size", type=int, default=100,
                        help="Products per batch before progress report")
    parser.add_argument("--dry-run", action="store_true",
                        help="Count products without actually embedding")
    parser.add_argument("--skip-existing", action="store_true", default=True,
                        help="Skip products that already have a valid embedding")
    parser.add_argument("--rebuild-index", action="store_true", default=True,
                        help="Rebuild FAISS index after embedding all products")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)

    # Read all catalog products
    if args.skip_existing:
        rows = conn.execute("""
            SELECT pc.id, pc.sku_name, pc.image_url, pc.description
            FROM product_catalog pc
            LEFT JOIN product_embeddings pe ON pe.product_id = pc.id AND pe.is_valid = TRUE
            WHERE pe.product_id IS NULL
            ORDER BY pc.id
        """).fetchall()
        print(f"Found {len(rows)} products without valid embeddings.")
    else:
        rows = conn.execute("""
            SELECT id, sku_name, image_url, description
            FROM product_catalog
            ORDER BY id
        """).fetchall()
        print(f"Found {len(rows)} total catalog products.")

    conn.close()

    if args.dry_run:
        print("[dry-run] No embeddings written.")
        return

    success = 0
    text_fallback = 0
    failed = 0
    t0 = time.perf_counter()

    for product_id, name, image_url, description in tqdm(rows, unit="product"):
        # Try image embedding first
        emb = None
        if image_url:
            emb = fetch_image_embedding(image_url)

        if emb is not None:
            # Store pre-computed embedding directly into the DB
            import sqlite3 as _sl
            conn2 = _sl.connect(args.db)
            conn2.execute("""
                INSERT OR REPLACE INTO product_embeddings
                (product_id, embedding, model_version, created_at, is_valid)
                VALUES (?, ?, 'clip-vit-base-patch32', datetime('now'), TRUE)
            """, (product_id, emb.astype(np.float32).tobytes()))
            conn2.execute("UPDATE product_catalog SET has_embedding = TRUE WHERE id = ?",
                          (product_id,))
            conn2.commit()
            conn2.close()
            success += 1

        else:
            # Text fallback
            text = description or name or ""
            if text:
                ok = embeddings_manager.add_product_embedding(
                    product_id=product_id,
                    product_name=name or "",
                    product_description=description or "",
                )
                if ok:
                    text_fallback += 1
                    success += 1
                else:
                    failed += 1
            else:
                failed += 1

    elapsed = time.perf_counter() - t0
    print(
        f"\nEmbedding complete: {success} ok "
        f"({text_fallback} text-fallback), {failed} failed "
        f"in {elapsed:.1f}s"
    )

    if args.rebuild_index:
        print("Rebuilding FAISS catalog index…")
        t1 = time.perf_counter()
        ok = embeddings_manager.rebuild_catalog_index()
        print(
            f"Index rebuild {'succeeded' if ok else 'FAILED'} "
            f"in {time.perf_counter() - t1:.1f}s"
        )
        stats = embeddings_manager.get_index_stats()
        print(f"Catalog index size: {stats['catalog_index_size']} vectors")


if __name__ == "__main__":
    main()
