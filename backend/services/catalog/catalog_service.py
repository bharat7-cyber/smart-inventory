import sqlite3

class CatalogService:

    def search(self, product_name):

        conn = sqlite3.connect("smart_inventory.db")

        cur = conn.cursor()

        cur.execute("""
        SELECT image_url
        FROM product_catalog
        WHERE sku_name LIKE ?
        LIMIT 1
        """, (f"%{product_name}%",))

        row = cur.fetchone()

        conn.close()

        if not row:
            return None

        return row[0]

catalog_service = CatalogService()