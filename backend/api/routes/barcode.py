"""
api/routes/barcode.py
Barcode scanning via image upload or live camera frame.
"""
import os
import uuid
from datetime import datetime, date
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from services.barcode.product_lookup import product_lookup_service
from db.database import get_db
from db.models import BarcodeRecord, Product, ExpiryAlert, DeadStock
from models.schemas import BarcodeRecordCreate, BarcodeRecordOut, InventoryAddRequest, InventoryAddResponse
from services.barcode.barcode_service import barcode_service
from api.deps import get_current_user
from core.logger import logger
from services.barcode.barcode_activation_service import barcode_activation_service
from pydantic import BaseModel

class BarcodeActivationRequest(BaseModel):
    invoice_id: int
    barcode_record_id: int

router = APIRouter(prefix="/barcode", tags=["Barcode"])
BARCODE_UPLOAD_DIR = "uploads/barcodes"
os.makedirs(BARCODE_UPLOAD_DIR, exist_ok=True)


@router.post("/scan", response_model=List[BarcodeRecordOut], status_code=201)
async def scan_barcode(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Upload an image containing a barcode/QR code.
    Decodes, parses metadata, saves to DB, and returns records.
    """
    if not file.content_type.startswith("image/"):
        raise HTTPException(400, "File must be an image")

    contents = await file.read()
    decoded = barcode_service.scan_image_bytes(contents)

    if not decoded:
        raise HTTPException(422, "No barcode detected in the image")

    # Save image
    ext = file.filename.rsplit(".", 1)[-1] if "." in file.filename else "jpg"
    filename = f"{uuid.uuid4().hex}.{ext}"
    image_path = os.path.join(BARCODE_UPLOAD_DIR, filename)
    with open(image_path, "wb") as f:
        f.write(contents)

    saved_records = []
    for data in decoded:
        product_data = await product_lookup_service.lookup(data["barcode_value"])

        if product_data:
            data["product_name"] = product_data.get("name") or f"Product-{data['barcode_value']}"
            data["brand"] = product_data.get("brand")
            data["category"] = product_data.get("category")
            data["weight"] = product_data.get("weight")
            data["image_url"] = product_data.get("image_url")
        else:
            data["product_name"] = f"Product-{data['barcode_value']}"
            data["brand"] = None
            data["category"] = None
            data["weight"] = None
            data["image_url"] = None

        record = BarcodeRecord(
            barcode_value=data["barcode_value"],
            barcode_type=data.get("barcode_type"),
            product_name=data.get("product_name"),
            brand=data.get("brand"),
            category=data.get("category"),
            weight=data.get("weight"),
            image_url=data.get("image_url"),
            image_path=image_path,
            batch_number=data.get("batch_number"),
            manufacturing_date=data.get("manufacturing_date"),
            expiry_date=data.get("expiry_date"),
        )
        
        db.add(record)
        await db.flush()
        saved_records.append(record)

    await db.commit()
    for r in saved_records:
        await db.refresh(r)
    return saved_records


@router.post("/manual", response_model=BarcodeRecordOut, status_code=201)
async def create_barcode_manual(
    payload: BarcodeRecordCreate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Manually enter barcode metadata."""
    record_data = payload.model_dump()
    if not record_data.get("product_name"):
        record_data["product_name"] = f"Product-{record_data['barcode_value']}"
        
    record = BarcodeRecord(**record_data)
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return record


@router.post("/add-to-inventory", response_model=InventoryAddResponse, status_code=200)
async def add_to_inventory(
    payload: InventoryAddRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Intake process using a barcode record identifier.
    Creates/updates the relevant product stock, handles ExpiryAlert and DeadStock tracking.
    """
    record = await db.get(BarcodeRecord, payload.barcode_record_id)
    if not record:
        raise HTTPException(404, "Barcode record not found")

    # 1. Product Management
    product_stmt = select(Product).where(Product.barcode == record.barcode_value)
    product = (await db.execute(product_stmt)).scalar_one_or_none()

    now = datetime.utcnow()
    if product:
        product.current_stock += payload.quantity
        product.unit_type = payload.unit_type
        product.updated_at = now
    else:
        product = Product(
            name=record.product_name or f"Product-{record.barcode_value}",
            category=record.category,
            brand=record.brand,
            barcode=record.barcode_value,
            weight=record.weight,
            image_url=record.image_url,
            unit_type=payload.unit_type,
            current_stock=payload.quantity,
            created_at=now,
            updated_at=now
        )
        db.add(product)
    
    # Force state registration to guarantee validation parameters sync flawlessly
    await db.flush()

    # Link product back to the scanned logging record
    record.product_id = product.id

    # 2. Expiry Management
    if record.expiry_date:
        today_date = date.today()
        days_remaining = (record.expiry_date - today_date).days
        
        if record.expiry_date < today_date:
            alert_type = "expired"
        elif days_remaining <= 30:
            alert_type = "expiring_soon"
        else:
            alert_type = "active"

        # FIXED: Explicitly provide matching product foreign key parameter references
        expiry_alert = ExpiryAlert(
        barcode_record_id=record.id,
        product_name=product.name,
        expiry_date=record.expiry_date,
        days_remaining=max(0, days_remaining),
        alert_type=alert_type,
        is_resolved=False,
        created_at=now
        
)

    # 3. Dead Stock Management
    dead_stock_stmt = select(DeadStock).where(DeadStock.product_id == product.id)
    dead_stock = (await db.execute(dead_stock_stmt)).scalar_one_or_none()

    if dead_stock:
        dead_stock.days_inactive = 0
        dead_stock.last_movement = now
        dead_stock.is_dead_stock = False
    else:
        dead_stock = DeadStock(
            product_id=product.id,
            days_inactive=0,
            last_movement=now,
            is_dead_stock=False
        )
        db.add(dead_stock)

    await db.commit()
    await db.refresh(product)

    return {
        "success": True,
        "message": f"Successfully processed inventory entry for {product.name}",
        "product_id": product.id,
        "current_stock": product.current_stock
    }


@router.get("/", response_model=List[BarcodeRecordOut])
async def list_barcodes(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
    product_name: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
):
    q = select(BarcodeRecord).order_by(BarcodeRecord.scanned_at.desc()).limit(limit).offset(offset)
    if product_name:
        q = q.where(BarcodeRecord.product_name.ilike(f"%{product_name}%"))
    records = (await db.execute(q)).scalars().all()
    return records


@router.get("/{record_id}", response_model=BarcodeRecordOut)
async def get_barcode(record_id: int, db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    record = await db.get(BarcodeRecord, record_id)
    if not record:
        raise HTTPException(404, "Record not found")
    return record


@router.post("/activate-product")
async def activate_product(
    payload: BarcodeActivationRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Barcode → Product Activation
    """

    result = await barcode_activation_service.activate(
        invoice_id=payload.invoice_id,
        barcode_record_id=payload.barcode_record_id,
        db=db
    )

    return result


@router.delete("/{record_id}", status_code=204)
async def delete_barcode(record_id: int, db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    record = await db.get(BarcodeRecord, record_id)
    if not record:
        raise HTTPException(404, "Record not found")
    await db.delete(record)
    await db.commit()
    