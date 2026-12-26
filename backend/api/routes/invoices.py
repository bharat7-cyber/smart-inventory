"""
api/routes/invoices.py
Invoice upload, OCR processing, CRUD, and listing endpoints.
"""
import os
import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from fastapi import Request

from db.database import get_db
from db.models import Invoice, InvoiceItem, Product
from models.schemas import InvoiceCreate, InvoiceOut, OCRResult, InvoiceItemCreate
from services.ocr.ocr_service import ocr_service
from api.deps import get_current_user
from core.config import settings
from core.logger import logger

router = APIRouter(prefix="/invoices", tags=["Invoices"])
UPLOAD_DIR = "uploads/invoices"
os.makedirs(UPLOAD_DIR, exist_ok=True)


# ── OCR Upload ─────────────────────────────────────────────────

@router.post("/upload-ocr", response_model=OCRResult)
async def upload_and_ocr(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Upload an invoice image and run OCR. Returns extracted items (does NOT save invoice yet)."""
    if not file.content_type.startswith("image/"):
        raise HTTPException(400, "File must be an image")

    contents = await file.read()
    result = await ocr_service.extract_from_bytes(contents)
    return result


@router.post("/upload-save", response_model=InvoiceOut, status_code=201)
async def upload_and_save(
    file: UploadFile = File(...),
    invoice_number: str = Form(...),
    supplier_name: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Upload invoice image → OCR → save invoice + items to DB.
    """
    if not file.content_type.startswith("image/"):
        raise HTTPException(400, "File must be an image")

    contents = await file.read()
    ocr_result = await ocr_service.extract_from_bytes(contents)

    # Save image
    ext = file.filename.rsplit(".", 1)[-1] if "." in file.filename else "jpg"
    filename = f"{uuid.uuid4().hex}.{ext}"
    image_path = os.path.join(UPLOAD_DIR, filename)
    with open(image_path, "wb") as f:
        f.write(contents)

    # Check for duplicate invoice number
    existing = (await db.execute(select(Invoice).where(Invoice.invoice_number == invoice_number))).scalar_one_or_none()
    if existing:
        raise HTTPException(400, f"Invoice {invoice_number} already exists")

    invoice = Invoice(
        invoice_number=invoice_number,
        supplier_name=supplier_name,
        image_path=image_path,
        status="pending",
    )
    db.add(invoice)
    await db.flush()

    for item_data in ocr_result["extracted_items"]:
        # Find or create product
        product = (await db.execute(select(Product).where(Product.name == item_data.product_name))).scalar_one_or_none()
        if not product:
            product = Product(name=item_data.product_name)
            db.add(product)
            await db.flush()

        item = InvoiceItem(
            invoice_id=invoice.id,
            product_id=product.id,
            product_name=item_data.product_name,
            expected_qty=item_data.expected_qty,
        )
        db.add(item)

    await db.commit()
    return await _load_invoice(invoice.id, db)


@router.post("/manual", response_model=InvoiceOut, status_code=201)
async def create_manual_invoice(
    payload: InvoiceCreate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Create an invoice manually (without image/OCR)."""
    existing = (await db.execute(select(Invoice).where(Invoice.invoice_number == payload.invoice_number))).scalar_one_or_none()
    if existing:
        raise HTTPException(400, "Invoice number already exists")

    invoice = Invoice(
        invoice_number=payload.invoice_number,
        supplier_name=payload.supplier_name,
        status="pending",
    )
    db.add(invoice)
    await db.flush()

    for item_data in payload.items:
        product = (await db.execute(select(Product).where(Product.name == item_data.product_name))).scalar_one_or_none()
        if not product:
            product = Product(name=item_data.product_name)
            db.add(product)
            await db.flush()

        item = InvoiceItem(
            invoice_id=invoice.id,
            product_id=product.id,
            product_name=item_data.product_name,
            expected_qty=item_data.expected_qty,
        )
        db.add(item)

    await db.commit()
    return await _load_invoice(invoice.id, db)


@router.get("/", response_model=List[InvoiceOut])
async def list_invoices(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user),
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
):
    print("\n========== INVOICE DEBUG ==========")
    print("USER:", current_user)
    print("AUTH:", request.headers.get("authorization"))
    print("==================================\n")

    q = select(Invoice).options(
        selectinload(Invoice.items)
    ).order_by(Invoice.created_at.desc())

    if status:
        q = q.where(Invoice.status == status)

    q = q.limit(limit).offset(offset)

    invoices = (await db.execute(q)).scalars().all()

    return invoices


@router.get("/{invoice_id}", response_model=InvoiceOut)
async def get_invoice(invoice_id: int, db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    inv = await _load_invoice(invoice_id, db)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv


# ── Helpers ────────────────────────────────────────────────────

async def _load_invoice(invoice_id: int, db: AsyncSession):
    result = await db.execute(
        select(Invoice)
        .options(selectinload(Invoice.items))
        .where(Invoice.id == invoice_id)
    )
    return result.scalar_one_or_none()
