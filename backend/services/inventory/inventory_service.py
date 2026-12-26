"""
services/inventory/inventory_service.py
Business logic for:
  - Dead stock detection
  - Expiry alert generation
  - Dashboard stats aggregation
"""
from datetime import datetime, date, timedelta, timezone
from typing import List

from sqlalchemy import select, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.logger import logger
from db.models import (
    Product, BarcodeRecord, ExpiryAlert,
    DeadStock, Invoice, InvoiceItem, VerificationReport
)
from models.schemas import DashboardStats


class InventoryService:

    # ── Dead Stock ─────────────────────────────────────────────

    async def run_dead_stock_analysis(self, db: AsyncSession) -> int:
        """
        Checks all products. Flags as dead stock if last_sold_date is
        older than DEAD_STOCK_THRESHOLD_DAYS or if no sale recorded.
        Returns count of newly flagged products.
        """
        threshold = datetime.utcnow() - timedelta(days=settings.DEAD_STOCK_THRESHOLD_DAYS)
        result = await db.execute(select(Product))
        products: List[Product] = result.scalars().all()
        flagged = 0

        for product in products:
            is_dead = (
                product.last_sold_date is None or
                product.last_sold_date < threshold
            )
            days_inactive = 0
            if product.last_sold_date:
                days_inactive = (datetime.utcnow() - product.last_sold_date).days
            else:
                days_inactive = (datetime.utcnow() - product.created_at).days

            # Upsert dead stock record
            ds_result = await db.execute(
                select(DeadStock).where(DeadStock.product_id == product.id)
            )
            ds = ds_result.scalar_one_or_none()

            if ds is None:
                ds = DeadStock(product_id=product.id)
                db.add(ds)

            ds.days_inactive = days_inactive
            ds.last_movement = product.last_sold_date
            ds.is_dead_stock = is_dead
            if is_dead and ds.flagged_at is None:
                ds.flagged_at = datetime.utcnow()
                flagged += 1
            elif not is_dead:
                ds.flagged_at = None
                ds.resolved_at = datetime.utcnow()

        await db.commit()
        logger.info("Dead stock analysis complete — {} newly flagged", flagged)
        return flagged

    # ── Expiry Alerts ──────────────────────────────────────────

    async def run_expiry_check(self, db: AsyncSession) -> int:
        """
        Scans all barcode records with expiry dates.
        Creates/updates ExpiryAlert records for items expiring soon or already expired.
        Returns count of new alerts.
        """
        today = date.today()
        threshold = today + timedelta(days=settings.EXPIRY_ALERT_DAYS)

        result = await db.execute(
            select(BarcodeRecord).where(BarcodeRecord.expiry_date.isnot(None))
        )
        records: List[BarcodeRecord] = result.scalars().all()
        new_alerts = 0

        for record in records:
            exp = record.expiry_date
            days_remaining = (exp - today).days
            if exp > threshold:
                continue  # Fine — no alert needed

            alert_type = "expired" if exp <= today else "expiring_soon"

            # Check for existing unresolved alert
            existing = await db.execute(
                select(ExpiryAlert).where(
                    ExpiryAlert.barcode_record_id == record.id,
                    ExpiryAlert.is_resolved == False,
                )
            )
            alert = existing.scalar_one_or_none()

            if alert is None:
                alert = ExpiryAlert(
                    barcode_record_id=record.id,
                    product_name=record.product_name or "Unknown",
                    expiry_date=exp,
                    days_remaining=days_remaining,
                    alert_type=alert_type,
                )
                db.add(alert)
                new_alerts += 1
            else:
                alert.days_remaining = days_remaining
                alert.alert_type = alert_type

        await db.commit()
        logger.info("Expiry check complete — {} new alerts", new_alerts)
        return new_alerts

    # ── Dashboard Stats ────────────────────────────────────────

    async def get_dashboard_stats(self, db: AsyncSession) -> DashboardStats:
        today = date.today()

        total_products = (await db.execute(select(func.count(Product.id)))).scalar() or 0
        total_invoices = (await db.execute(select(func.count(Invoice.id)))).scalar() or 0
        total_verified = (await db.execute(
            select(func.count(Invoice.id)).where(Invoice.status == "verified")
        )).scalar() or 0
        active_inventory = (await db.execute(
            select(func.sum(Product.current_stock))
        )).scalar() or 0
        dead_stock_count = (await db.execute(
            select(func.count(DeadStock.id)).where(DeadStock.is_dead_stock == True)
        )).scalar() or 0
        expiring_soon = (await db.execute(
            select(func.count(ExpiryAlert.id)).where(
                ExpiryAlert.alert_type == "expiring_soon",
                ExpiryAlert.is_resolved == False,
            )
        )).scalar() or 0
        expired = (await db.execute(
            select(func.count(ExpiryAlert.id)).where(
                ExpiryAlert.alert_type == "expired",
                ExpiryAlert.is_resolved == False,
            )
        )).scalar() or 0
        pending_verifications = (await db.execute(
            select(func.count(Invoice.id)).where(Invoice.status == "pending")
        )).scalar() or 0

        return DashboardStats(
            total_products=total_products,
            total_invoices=total_invoices,
            total_verified=total_verified,
            active_inventory_value=int(active_inventory),
            dead_stock_count=dead_stock_count,
            expiring_soon_count=expiring_soon,
            expired_count=expired,
            pending_verifications=pending_verifications,
        )


inventory_service = InventoryService()
