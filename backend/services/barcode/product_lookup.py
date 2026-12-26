import sqlite3
import httpx

class ProductLookupService:

    async def lookup(self, barcode: str):

        # STEP 1 - Local Catalog Search
        conn = sqlite3.connect("smart_inventory.db")
        cur = conn.cursor()

        cur.execute("""
            SELECT
                sku_name,
                brand,
                category,
                sku_size,
                image_url
            FROM product_catalog
            WHERE ean_code = ?
        """, (barcode,))

        row = cur.fetchone()
        conn.close()

        if row:
            return {
                "name": row[0],
                "brand": row[1],
                "category": row[2],
                "weight": row[3],
                "image_url": row[4],
                "barcode": barcode
            }

        # STEP 2 - OpenFoodFacts Fallback
        url = f"https://world.openfoodfacts.org/api/v0/product/{barcode}.json"

        async with httpx.AsyncClient() as client:
            response = await client.get(url, timeout=10)

            

        if response.status_code != 200:
            return None

        data = response.json()

        if data.get("status") != 1:
         print(f"[OPENFOODFACTS NOT FOUND] {barcode}")
         return None

        print(f"[OPENFOODFACTS FOUND] {barcode}")

        product = data["product"]

        return {
            "name": product.get("product_name"),
            "brand": product.get("brands"),
            "category": product.get("categories"),
            "weight": product.get("quantity"),
            "image_url": product.get("image_url"),
            "barcode": product.get("code")
        }

product_lookup_service = ProductLookupService()