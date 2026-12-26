# ─── FULL REWRITE / APPEND FOR api/routes/inventory.py ──────────────────

from typing import List, Optional
from datetime import datetime, date
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.database import get_db
from db.models import ExpiryAlert, DeadStock, Product, BarcodeRecord
from models.schemas import (
    ExpiryAlertOut, 
    DeadStockOut, 
    ProductCreate, 
    ProductOut, 
    DashboardStats,
    InventoryAddRequest,
    InventoryAddResponse
)
from services.inventory.inventory_service import inventory_service
from api.deps import get_current_user
from core.logger import logger

router = APIRouter(prefix="/inventory", tags=["Inventory"])


@router.post("/products/add-from-barcode", response_model=InventoryAddResponse, status_code=status.HTTP_201_CREATED)
async def add_from_barcode(
    payload: InventoryAddRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user)
):
    
   
    
    # 1. Fetch BarcodeRecord using barcode_record_id
    barcode_result = await db.execute(
        select(BarcodeRecord).where(BarcodeRecord.id == payload.barcode_record_id)
    )
    barcode_record = barcode_result.scalar_one_or_none()
    
    if not barcode_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail=f"Barcode record with ID {payload.barcode_record_id} does not exist"
        )

    if not barcode_record.product_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Barcode record metadata is missing an associated product name"
        )

    now = datetime.utcnow()
    today = date.today()

    # 2. Search Product table using unique barcode value
    product = None
    if barcode_record.barcode_value:
        product_result = await db.execute(
            select(Product).where(Product.barcode == barcode_record.barcode_value)
        )
        product = product_result.scalar_one_or_none()

    # Fallback to product name if barcode lookup did not match
    if not product:
        product_name_result = await db.execute(
            select(Product).where(Product.name == barcode_record.product_name)
        )
        product = product_name_result.scalar_one_or_none()

    # 3. Create or update Product record
    if not product:
        product = Product(
            name=barcode_record.product_name,
            barcode=barcode_record.barcode_value,
            brand=barcode_record.brand,
            category=barcode_record.category or "General",
            weight=barcode_record.weight,
            image_url=barcode_record.image_url,
            unit_type=payload.unit_type,
            current_stock=payload.quantity,
            created_at=now,
            updated_at=now
        )
        db.add(product)
        await db.flush()  # Populates product.id context without finalizing transaction
    else:
        product.current_stock += payload.quantity
        product.unit_type = payload.unit_type
        product.updated_at = now

    # 4. Expiry Module Integration
    if hasattr(barcode_record, "expiry_date") and barcode_record.expiry_date:
        expiry_target = barcode_record.expiry_date
        
        # Check if an alert already exists for this exact product and date range
        alert_result = await db.execute(
            select(ExpiryAlert).where(
                ExpiryAlert.product_name == product.name,
                ExpiryAlert.expiry_date == expiry_target,
                ExpiryAlert.is_resolved == False
            )
        )
        existing_alert = alert_result.scalar_one_or_none()
        
        if not existing_alert:
            days_remaining = (expiry_target - today).days
            
            # Map context alert severity layout bands
            if days_remaining <= 0:
                alert_type = "expired"
            elif days_remaining <= 30:
                alert_type = "expiring_soon"
            else:
                alert_type = "normal"

            expiry_alert = ExpiryAlert(
                product_name=product.name,
                expiry_date=expiry_target,
                days_remaining=max(0, days_remaining),
                alert_type=alert_type,
                is_resolved=False,
                created_at=now
            )
            db.add(expiry_alert)

    # 5. Dead Stock Integration
    dead_stock_result = await db.execute(
        select(DeadStock).where(DeadStock.product_id == product.id)
    )
    existing_dead_stock = dead_stock_result.scalar_one_or_none()
    
    if not existing_dead_stock:
        dead_stock = DeadStock(
            product_id=product.id,
            days_inactive=0,
            is_dead_stock=False,
            last_movement=now
        )
        db.add(dead_stock)
    else:
        existing_dead_stock.days_inactive = 0
        existing_dead_stock.is_dead_stock = False
        existing_dead_stock.last_movement = now

    # 6. Atomic Database Commit execution context
    await db.commit()
    await db.refresh(product)

    return InventoryAddResponse(
        success=True,
        message="Inventory updated successfully",
        product_id=product.id,
        current_stock=product.current_stock
    )


# ─────────────────────────────────────────────────────────────
# REMAINING ROUTE BLUEPRINTS (Dashboard & Product Lists)
# ─────────────────────────────────────────────────────────────

@router.get("/dashboard", response_model=DashboardStats)
async def get_dashboard(db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    return await inventory_service.get_dashboard_stats(db)


@router.get("/products", response_model=List[ProductOut])
async def list_products(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
    limit: int = 100,
    offset: int = 0,
):
    result = await db.execute(
        select(Product)
        .order_by(Product.name)
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


# ─────────────────────────────────────────────────────────────
# EXPIRY ALERTS
# ─────────────────────────────────────────────────────────────

@router.post("/expiry/run-check")
async def run_expiry_check(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user)
):
    count = await inventory_service.run_expiry_check(db)
    return {"new_alerts": count}


@router.get("/expiry/alerts", response_model=List[ExpiryAlertOut])
async def list_expiry_alerts(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
    alert_type: Optional[str] = None,
    resolved: bool = False,
    limit: int = 100,
):
    q = (
        select(ExpiryAlert)
        .where(ExpiryAlert.is_resolved == resolved)
        .limit(limit)
    )

    if alert_type:
        q = q.where(ExpiryAlert.alert_type == alert_type)

    result = await db.execute(q)
    return result.scalars().all()


@router.patch("/expiry/alerts/{alert_id}/resolve")
async def resolve_alert(
    alert_id: int,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user)
):
    alert = await db.get(ExpiryAlert, alert_id)

    if not alert:
        raise HTTPException(404, "Alert not found")

    alert.is_resolved = True
    await db.commit()

    return {"resolved": True}


# ─────────────────────────────────────────────────────────────
# DEAD STOCK
# ─────────────────────────────────────────────────────────────

@router.post("/dead-stock/run-analysis")
async def run_dead_stock_analysis(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user)
):
    count = await inventory_service.run_dead_stock_analysis(db)
    return {"newly_flagged": count}


@router.get("/dead-stock", response_model=List[DeadStockOut])
async def list_dead_stock(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
    only_dead: bool = False,
    limit: int = 100,
):
    q = (
        select(DeadStock, Product.name.label("product_name"))
        .join(Product, Product.id == DeadStock.product_id)
        .limit(limit)
    )

    if only_dead:
        q = q.where(DeadStock.is_dead_stock == True)

    rows = (await db.execute(q)).all()

    results = []

    for ds, product_name in rows:
        item = {
            "id": ds.id,
            "product_id": ds.product_id,
            "product_name": product_name,
            "days_inactive": ds.days_inactive,
            "last_movement": ds.last_movement,
            "is_dead_stock": ds.is_dead_stock,
            "flagged_at": ds.flagged_at,
        }
        results.append(item)

    return results