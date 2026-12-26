"""
db/migrations/run_migrations.py

Idempotent Python migration runner for the product catalog schema.

Usage:
    python db/migrations/run_migrations.py [--db PATH]
"""
import argparse
import sqlite3
import sys


def run(db_path: str = "smart_inventory.db"):
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")

    # product_catalog
    conn.execute("""
        CREATE TABLE IF NOT EXISTS product_catalog (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            sku_name        TEXT    NOT NULL,
            sku_code        TEXT,
            brand           TEXT,
            category        TEXT,
            subcategory     TEXT,
            description     TEXT,
            image_url       TEXT,
            barcode         TEXT,
            has_embedding   BOOLEAN NOT NULL DEFAULT FALSE,
            created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
            updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pc_sku ON product_catalog (sku_name)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pc_barcode ON product_catalog (barcode)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pc_emb ON product_catalog (has_embedding)"
    )

    # product_embeddings
    conn.execute("""
        CREATE TABLE IF NOT EXISTS product_embeddings (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id     INTEGER NOT NULL
                               REFERENCES product_catalog(id) ON DELETE CASCADE,
            embedding      BLOB    NOT NULL,
            model_version  TEXT    NOT NULL DEFAULT 'clip-vit-base-patch32',
            is_valid       BOOLEAN NOT NULL DEFAULT TRUE,
            created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_pe_product_id
            ON product_embeddings (product_id)
    """)

    # Add has_embedding to products table (idempotent)
    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(products)").fetchall()
    }
    if "has_embedding" not in existing_cols:
        try:
            conn.execute(
                "ALTER TABLE products ADD COLUMN has_embedding BOOLEAN NOT NULL DEFAULT FALSE"
            )
            print("Added has_embedding column to products table.")
        except Exception as exc:
            print(f"Note: could not add has_embedding to products: {exc}")

    # global_search_cache (owned by GlobalProductSearchService but can be
    # pre-created here so the DB file is consistent)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS global_search_cache (
            query_hash TEXT PRIMARY KEY,
            query_text TEXT NOT NULL,
            candidates TEXT NOT NULL,
            created_at REAL NOT NULL
        )
    """)

    conn.commit()
    conn.close()
    print(f"Migrations applied successfully to '{db_path}'.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="smart_inventory.db")
    args = parser.parse_args()
    run(args.db)
