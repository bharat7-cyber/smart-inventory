import pandas as pd
from pathlib import Path
import sqlite3



DB_PATH = "smart_inventory.db"
DATASET_DIR = "datasets/product_catalog"

conn = sqlite3.connect(DB_PATH)
cursor = conn.cursor()

inserted = 0


def clean_price(value):
    if value is None:
        return None

    value = str(value)

    value = value.replace("₹", "")
    value = value.replace(",", "")
    value = value.strip()

    if value == "" or value.lower() == "nan":
        return None

    try:
        return float(value)
    except:
        return None
    

for file in Path(DATASET_DIR).glob("*.xlsx"):
    try:
        print(f"Processing: {file.name}")

        df = pd.read_excel(file)

        for _, row in df.iterrows():

            ean = str(row.get("EAN Code", "")).strip()

            if not ean or ean == "nan":
                continue

            cursor.execute(
                """
                INSERT OR IGNORE INTO product_catalog
                (
                    ean_code,
                    sku_name,
                    brand,
                    category,
                    sub_category,
                    sub_sub_category,
                    sku_size,
                    mrp,
                    image_url,
                    product_link,
                    description
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ean,
                    str(row.get("SKU Name", "")),
                    str(row.get("Brand", "")),
                    str(row.get("Category", "")),
                    str(row.get("Sub-Category", "")),
                    str(row.get("Sub-sub-Category", "")),
                    str(row.get("SKU Size", "")),
                    clean_price(row.get("MRP")),
                    str(row.get("Image Link", "")),
                    str(row.get("Product Link", "")),
                    str(row.get("About the Product", "")),
                ),
            )

            inserted += 1

    except Exception as e:
        print(f"ERROR in {file.name}: {e}")

conn.commit()

print(f"\nImported rows: {inserted}")

conn.close()