import sqlite3


PRODUCT_CLASS_MAP = {

    "oreo biscuit": "Oreo-biscuit",
    "oreo": "Oreo-biscuit",

    "kitkat": "Kitkat",
    "nestle kitkat": "Kitkat",

    "dairy milk": "Dairy-Milk",
    "cadbury dairy milk": "Dairy-Milk",

    "parachute coconut oil": "coconut-oil",
    "coconut oil": "coconut-oil",

    "frooti": "frootti",
}

def search_catalog(product_name):

    conn = sqlite3.connect(
        "smart_inventory.db"
    )

    cur = conn.cursor()

    cur.execute(
        """
        SELECT sku_name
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

    return row


def get_yolo_class(product_name):

    if not product_name:
        return None

    product_name = (
        product_name
        .strip()
        .lower()
    )

    if product_name in PRODUCT_CLASS_MAP:
        return PRODUCT_CLASS_MAP[product_name]

    catalog_match = search_catalog(product_name)

    if catalog_match:
        product = catalog_match[0]

        print(
            f"[CATALOG FOUND] {product}"
        )

        return (
            product.lower()
            .replace(" ", "-")
            .replace("/", "-")
        )

    return None