"""
services/barcode/barcode_activation_service.py

Orchestrates the full barcode-guided product activation workflow:

    1.  Receive invoice_id + barcode_record_id
    2.  Fetch BarcodeRecord from DB
    3.  Resolve matching Product (via barcode_value → Product.barcode,
        then fall back to name matching)
    4.  Find the matching InvoiceItem inside the given invoice
    5.  If another product is currently active, pause it and save its count
    6.  Activate the new product (or resume it if it was previously paused)
    7.  Synchronise detection_service class filter and counter
    8.  Persist changes to the DB and return a structured result dict

Error conditions are raised as FastAPI HTTPExceptions so the calling
route handler does not need to add extra error-handling boilerplate.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.logger import logger
from db.models import BarcodeRecord, Invoice, InvoiceItem, Product
from services.cv.active_product_manager import active_product_manager
from services.cv.detection_service import detection_service
from services.mapping.product_class_mapping import get_yolo_class


class BarcodeActivationService:
    """
    Stateless service class.  All mutable state lives in
    ``active_product_manager`` (in-memory) and the SQLite DB.

    Call :meth:`activate` from any async FastAPI route after a barcode
    has been scanned and a ``BarcodeRecord`` already exists in the DB.
    """

    # ── Public entry point ───────────────────────────────────────────────────

    async def activate(
        self,
        invoice_id: int,
        barcode_record_id: int,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """
        Run the full barcode → product → invoice-item activation pipeline.

        Parameters
        ----------
        invoice_id:
            The ``Invoice.id`` currently being verified.  Used to scope
            the InvoiceItem lookup and the ActiveProductManager state.
        barcode_record_id:
            The ``BarcodeRecord.id`` of the barcode that was just scanned.
        db:
            An active async SQLAlchemy session.

        Returns
        -------
        dict with keys:
            success         bool
            product_name    str
            invoice_item_id int
            expected_qty    int
            detected_qty    int  (the count the detection engine resumes from)
            message         str

        Raises
        ------
        HTTPException 404  – BarcodeRecord, Invoice, Product, or matching
                             InvoiceItem not found.
        HTTPException 409  – The scanned product is already the active item.
        HTTPException 422  – BarcodeRecord has no barcode_value to match on.
        """

        # ── Step 1: Fetch BarcodeRecord ──────────────────────────────────────
        barcode_record = await self._fetch_barcode_record(barcode_record_id, db)

        # ── Step 2: Resolve Product ──────────────────────────────────────────
        product = await self._resolve_product(barcode_record, db)

        # ── Step 3: Fetch Invoice with items ────────────────────────────────
        invoice = await self._fetch_invoice(invoice_id, db)

        # ── Step 4: Find matching InvoiceItem ────────────────────────────────
        target_item = self._find_invoice_item(
            invoice=invoice,
            product=product,
            barcode_record=barcode_record,
        )

        # ── Step 5: Guard — already active? ─────────────────────────────────
        current_active_id = active_product_manager.get_active_item(invoice_id)
        if current_active_id == target_item.id:
            logger.info(
                "BarcodeActivationService | invoice={} | item_id={} is already active — no-op",
                invoice_id,
                target_item.id,
            )
            raise HTTPException(
                status_code=409,
                detail=(
                    f"'{product.name}' is already the active product "
                    f"for invoice {invoice_id}."
                ),
            )

        # ── Step 6: Pause current product ────────────────────────────────────
        await self._pause_current(invoice_id=invoice_id, invoice=invoice, db=db)

        # ── Step 7: Determine resume count ───────────────────────────────────
        resume_count = self._determine_resume_count(
            invoice_id=invoice_id,
            target_item=target_item,
        )

        # ── Step 8: Activate target in DB ────────────────────────────────────
        await self._activate_item_in_db(
            invoice=invoice,
            target_item=target_item,
            db=db,
        )

        # ── Step 9: Update ActiveProductManager ──────────────────────────────
        active_product_manager.set_active_product(
            invoice_id=invoice_id,
            item_id=target_item.id,
            product_name=product.name,
            resume_count=resume_count,
        )

# ── Step 10: Synchronise detection_service ───────────────────────────
        

        yolo_class = get_yolo_class(product.name)

        if not yolo_class:
            raise HTTPException(
                status_code=400,
                detail=f"No YOLO mapping found for product '{product.name}'"
            )

        logger.info(
            "Activating YOLO class '{}' for product '{}'",
            yolo_class,
            product.name
        )

        detection_service.set_active_class(yolo_class)

        # Reset tracker state
        detection_service.reset_counter()

        # Resume previous count if product was paused
        detection_service.counter.count = resume_count

        # Persist resume count back to DB
        target_item.detected_qty = resume_count

        await db.commit()
        await db.refresh(target_item)

        action = "resumed" if resume_count > 0 else "activated"

        message = (
            f"Product '{product.name}' {action} successfully. "
            f"Detection counter set to {resume_count}."
        )

        logger.info(
            "BarcodeActivationService | invoice={} | item_id={} product='{}' {} | "
            "resume_count={} expected={}",
            invoice_id,
            target_item.id,
            product.name,
            action,
            resume_count,
            target_item.expected_qty,
        )

        return {
            "success": True,
            "product_name": product.name,
            "invoice_item_id": target_item.id,
            "expected_qty": target_item.expected_qty,
            "detected_qty": resume_count,
            "message": message,
        }

    # ── Private helpers ──────────────────────────────────────────────────────

    async def _fetch_barcode_record(
        self,
        barcode_record_id: int,
        db: AsyncSession,
    ) -> BarcodeRecord:
        """Fetch and validate a BarcodeRecord row."""
        record: Optional[BarcodeRecord] = await db.get(BarcodeRecord, barcode_record_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=f"BarcodeRecord id={barcode_record_id} not found.",
            )
        if not record.barcode_value:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"BarcodeRecord id={barcode_record_id} has no barcode_value "
                    "and cannot be used for product resolution."
                ),
            )
        return record

    async def _resolve_product(
        self,
        barcode_record: BarcodeRecord,
        db: AsyncSession,
    ) -> Product:
        """
        Resolve a Product from a BarcodeRecord using a two-stage strategy:

        1. Match on ``Product.barcode == barcode_record.barcode_value``
           (primary — exact barcode string match).
        2. If no barcode match, fall back to case-insensitive name match
           on ``barcode_record.product_name``.

        The two-stage approach handles the common scenario where a product
        was created via the invoice flow (name only, no barcode) before the
        physical barcode was ever scanned.
        """
        # Stage 1: exact barcode match
        result = await db.execute(
            select(Product).where(Product.barcode == barcode_record.barcode_value)
        )
        product: Optional[Product] = result.scalar_one_or_none()

        if product is not None:
            logger.debug(
                "BarcodeActivationService | product resolved via barcode match: id={} name='{}'",
                product.id,
                product.name,
            )
            return product

        # Stage 2: case-insensitive name fallback
        candidate_name: Optional[str] = (
            barcode_record.product_name
            or (f"Product-{barcode_record.barcode_value}" if barcode_record.barcode_value else None)
        )

        if candidate_name:
            result = await db.execute(
                select(Product).where(Product.name.ilike(candidate_name))
            )
            product = result.scalar_one_or_none()

        if product is not None:
            logger.debug(
                "BarcodeActivationService | product resolved via name fallback: id={} name='{}'",
                product.id,
                product.name,
            )
            return product

        raise HTTPException(
            status_code=404,
            detail=(
                f"No Product found for barcode_value='{barcode_record.barcode_value}' "
                f"or product_name='{candidate_name}'. "
                "Ensure the product has been added to inventory before activation."
            ),
        )

    async def _fetch_invoice(
        self,
        invoice_id: int,
        db: AsyncSession,
    ) -> Invoice:
        """Fetch an Invoice with all its InvoiceItems eagerly loaded."""
        result = await db.execute(
            select(Invoice)
            .options(selectinload(Invoice.items))
            .where(Invoice.id == invoice_id)
        )
        invoice: Optional[Invoice] = result.scalar_one_or_none()

        if invoice is None:
            raise HTTPException(
                status_code=404,
                detail=f"Invoice id={invoice_id} not found.",
            )

        if invoice.status in ("verified", "failed"):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Invoice id={invoice_id} is already in '{invoice.status}' status "
                    "and cannot accept new activations."
                ),
            )

        return invoice

    def _find_invoice_item(
        self,
        invoice: Invoice,
        product: Product,
        barcode_record: BarcodeRecord,
    ) -> InvoiceItem:
        """
        Locate the InvoiceItem inside *invoice* that corresponds to *product*.

        Matching strategy (applied in order, first match wins):

        1. ``item.product_id == product.id``  (strongest — FK already linked)
        2. Case-insensitive ``item.product_name == product.name``
        3. Case-insensitive ``item.product_name == barcode_record.product_name``
           (handles the case where the item name was typed slightly differently
           but the barcode record carries the correct mapping)
        """
        # Strategy 1: product_id FK match
        for item in invoice.items:
            if item.product_id is not None and item.product_id == product.id:
                return item

        # Strategy 2: exact (case-insensitive) product name match
        product_name_lower = product.name.lower()
        for item in invoice.items:
            if item.product_name.lower() == product_name_lower:
                return item

        # Strategy 3: barcode_record product_name match
        if barcode_record.product_name:
            bc_name_lower = barcode_record.product_name.lower()
            for item in invoice.items:
                if item.product_name.lower() == bc_name_lower:
                    return item

        raise HTTPException(
            status_code=404,
            detail=(
                f"No InvoiceItem found in invoice id={invoice.id} "
                f"for product '{product.name}'. "
                "Verify that the invoice was created with this product."
            ),
        )

    def _determine_resume_count(
        self,
        invoice_id: int,
        target_item: InvoiceItem,
    ) -> int:
        """
        Decide the detection counter starting value for *target_item*.

        Priority order:
        1. In-memory paused count from ActiveProductManager
           (most recent — accounts for counts accumulated after DB commit).
        2. ``target_item.detected_qty`` from DB
           (reliable after a restart or across sessions).
        3. 0 — fresh activation.
        """
        # Check in-memory paused state first (highest priority)
        saved_in_memory = active_product_manager.get_saved_count(
            invoice_id, target_item.id
        )
        if saved_in_memory is not None:
            logger.debug(
                "BarcodeActivationService | resume count from memory: item_id={} count={}",
                target_item.id,
                saved_in_memory,
            )
            return saved_in_memory

        # Fall back to DB value (e.g. after server restart)
        if target_item.detected_qty > 0:
            logger.debug(
                "BarcodeActivationService | resume count from DB: item_id={} detected_qty={}",
                target_item.id,
                target_item.detected_qty,
            )
            return target_item.detected_qty

        return 0

    async def _pause_current(
        self,
        invoice_id: int,
        invoice: Invoice,
        db: AsyncSession,
    ) -> None:
        """
        Pause the currently active InvoiceItem (if any) for *invoice_id*.

        - Saves the live detection_service counter value to ActiveProductManager.
        - Updates ``InvoiceItem.is_active`` / ``is_paused`` / ``detected_qty`` in DB.
        - Does NOT commit — caller owns the transaction boundary.
        """
        current_active_item_id = active_product_manager.get_active_item(invoice_id)

        # Also check the DB in case the manager has no record (e.g. first barcode
        # scan after a server restart where the manager state was lost).
        current_db_active: Optional[InvoiceItem] = next(
            (i for i in invoice.items if i.is_active), None
        )

        # Reconcile: use the DB item if manager has nothing, or if they agree
        item_to_pause: Optional[InvoiceItem] = None
        if current_active_item_id is not None:
            item_to_pause = next(
                (i for i in invoice.items if i.id == current_active_item_id),
                current_db_active,
            )
        else:
            item_to_pause = current_db_active

        if item_to_pause is None:
            logger.debug(
                "BarcodeActivationService | invoice={} | no current active item to pause",
                invoice_id,
            )
            return

        # Capture live count before resetting the counter
        live_count: int = detection_service.counter.count

        # Persist count to DB before pausing
        item_to_pause.detected_qty = live_count
        item_to_pause.is_active = False
        item_to_pause.is_paused = True
        self._sync_item_status(item_to_pause)

        # Save into memory manager
        active_product_manager.pause_current_product(
            invoice_id=invoice_id,
            current_count=live_count,
        )

        logger.info(
            "BarcodeActivationService | invoice={} | paused item_id={} product='{}' at count={}",
            invoice_id,
            item_to_pause.id,
            item_to_pause.product_name,
            live_count,
        )

    async def _activate_item_in_db(
        self,
        invoice: Invoice,
        target_item: InvoiceItem,
        db: AsyncSession,
    ) -> None:
        """
        Flip DB flags: deactivate all other items in the invoice,
        then set the target item as active.

        Does NOT commit — caller owns the transaction boundary.
        """
        # Deactivate every other item (without touching their detected_qty)
        for item in invoice.items:
            if item.id != target_item.id and item.is_active:
                item.is_active = False
                item.is_paused = True

        target_item.is_active = True
        target_item.is_paused = False

    @staticmethod
    def _sync_item_status(item: InvoiceItem) -> None:
        """
        Mirror the status-derivation logic used in detection.py so that
        every component in the system applies the same business rule.
        """
        if item.detected_qty >= item.expected_qty:
            item.status = "verified"
        elif item.detected_qty > 0:
            item.status = "partial"
        else:
            item.status = "pending"


# ── Module-level singleton ───────────────────────────────────────────────────

barcode_activation_service = BarcodeActivationService()
