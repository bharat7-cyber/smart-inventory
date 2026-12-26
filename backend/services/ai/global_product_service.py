import sqlite3
import httpx


class GlobalProductService:

    async def search(self, product_name):

        conn = sqlite3.connect(
            "smart_inventory.db"
        )

        cur = conn.cursor()

        cur.execute(
            """
            SELECT
                sku_name,
                brand,
                image_url
            FROM product_catalog
            WHERE LOWER(sku_name)
            LIKE ?
            LIMIT 1
            """,
            (
                f"%{product_name.lower()}%",
            )
        )

        row = cur.fetchone()

        conn.close()

        if row:

            return {
                "name": row[0],
                "brand": row[1],
                "image_url": row[2]
            }

        return None


global_product_service = (
    GlobalProductService()
)