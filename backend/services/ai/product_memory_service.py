import sqlite3
from datetime import datetime


class ProductMemoryService:

    def save(
        self,
        product_name,
        image_path,
        source="snapshot"
    ):

        conn = sqlite3.connect(
            "smart_inventory.db"
        )

        cur = conn.cursor()

        cur.execute("""
        CREATE TABLE IF NOT EXISTS
        product_memory(
            id INTEGER PRIMARY KEY,
            product_name TEXT,
            image_path TEXT,
            source TEXT,
            created_at TEXT
        )
        """)

        cur.execute("""
        INSERT INTO product_memory(
            product_name,
            image_path,
            source,
            created_at
        )
        VALUES (?,?,?,?)
        """,
        (
            product_name,
            image_path,
            source,
            str(datetime.utcnow())
        ))

        conn.commit()
        conn.close()

    async def learn(
        self,
        product_name,
        image_path
    ):

        self.save(
            product_name,
            image_path,
            "auto_learning"
        )


product_memory_service = (
    ProductMemoryService()
)