"""
models/schemas.py
Pydantic v2 request and response schemas used by FastAPI endpoints.
"""
from __future__ import annotations
from datetime import datetime, date
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, EmailStr, field_validator, Field


# ─────────────────────────────────────────────────────────────
# AUTH
# ─────────────────────────────────────────────────────────────
class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str
    role: str = "operator"


class UserOut(BaseModel):
    id: int
    username: str
    email: str
    role: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class LoginRequest(BaseModel):
    username: str
    password: str


# ─────────────────────────────────────────────────────────────
# PRODUCTS
# ─────────────────────────────────────────────────────────────
class ProductCreate(BaseModel):
    name: str
    category: Optional[str] = None

    brand: Optional[str] = None
    barcode: Optional[str] = None
    weight: Optional[str] = None
    image_url: Optional[str] = None

    unit_type: str = "pcs"
    current_stock: int = 0


class ProductOut(BaseModel):
    id: int
    name: str
    category: Optional[str]

    brand: Optional[str] = None
    barcode: Optional[str] = None
    weight: Optional[str] = None
    image_url: Optional[str] = None

    unit_type: str
    current_stock: int
    last_sold_date: Optional[datetime]
    created_at: datetime

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────────────────────
# INVOICES
# ─────────────────────────────────────────────────────────────
class InvoiceItemCreate(BaseModel):
    product_name: str
    expected_qty: int


class InvoiceCreate(BaseModel):
    invoice_number: str
    supplier_name: Optional[str] = None
    items: List[InvoiceItemCreate]


class InvoiceItemOut(BaseModel):
    id: int
    product_name: str
    expected_qty: int
    detected_qty: int
    status: str
    is_active: bool
    is_paused: bool

    model_config = {"from_attributes": True}


class InvoiceOut(BaseModel):
    id: int
    invoice_number: str
    supplier_name: Optional[str]
    status: str
    created_at: datetime
    verified_at: Optional[datetime]
    items: List[InvoiceItemOut] = []

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────────────────────
# OCR
# ─────────────────────────────────────────────────────────────
class OCRResult(BaseModel):
    raw_text: str
    extracted_items: List[InvoiceItemCreate]
    confidence: float


# ─────────────────────────────────────────────────────────────
# DETECTION / VERIFICATION
# ─────────────────────────────────────────────────────────────
class DetectionCreate(BaseModel):
    invoice_item_id: int
    product_name: str
    confidence: float
    bbox: List[float]           # [x1, y1, x2, y2]
    frame_id: int
    crossed_line: bool = False


class DetectionOut(BaseModel):
    id: int
    product_name: str
    confidence: float
    crossed_line: bool
    detected_at: datetime

    model_config = {"from_attributes": True}


class LiveStatusOut(BaseModel):
    invoice_id: int
    active_product: Optional[str]
    active_item_id: Optional[int]
    items: List[Dict[str, Any]]


# ─────────────────────────────────────────────────────────────
# PRODUCT SWITCHING
# ─────────────────────────────────────────────────────────────
class SwitchProductRequest(BaseModel):
    invoice_id: int
    target_item_id: int   # Switch to this InvoiceItem


class SwitchProductResponse(BaseModel):
    message: str
    paused_product: Optional[str]
    active_product: str
    active_item_id: int


# ─────────────────────────────────────────────────────────────
# BARCODE
# ─────────────────────────────────────────────────────────────
class BarcodeRecordCreate(BaseModel):
    barcode_value: str
    barcode_type: Optional[str] = None
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    weight: Optional[str] = None
    image_url: Optional[str] = None
    batch_number: Optional[str] = None
    manufacturing_date: Optional[date] = None
    expiry_date: Optional[date] = None


class BarcodeRecordOut(BaseModel):
    id: int
    barcode_value: str
    barcode_type: Optional[str]
    product_name: Optional[str]
    batch_number: Optional[str]
    manufacturing_date: Optional[date]
    expiry_date: Optional[date]
    scanned_at: datetime
    brand: Optional[str] = None
    category: Optional[str] = None
    weight: Optional[str] = None
    image_url: Optional[str] = None

    model_config = {"from_attributes": True}


# ─── ADD TO models/schemas.py ─────────────────────────────────────────

class InventoryAddRequest(BaseModel):
    barcode_record_id: int
    quantity: int
    unit_type: str

    @field_validator("unit_type")
    @classmethod
    def validate_unit_type(cls, v: str) -> str:
        valid_units = {"pcs", "box", "dozen", "carton", "packet", "bundle"}
        if v.lower() not in valid_units:
            raise ValueError(f"Invalid unit_type. Must be one of: {', '.join(valid_units)}")
        return v.lower()

class InventoryAddResponse(BaseModel):
    success: bool
    message: str
    product_id: int
    current_stock: int




# ─────────────────────────────────────────────────────────────
# EXPIRY
# ─────────────────────────────────────────────────────────────
class ExpiryAlertOut(BaseModel):
    id: int
    product_name: str
    expiry_date: date
    days_remaining: int
    alert_type: str
    is_resolved: bool
    created_at: datetime

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────────────────────
# DEAD STOCK
# ─────────────────────────────────────────────────────────────
class DeadStockOut(BaseModel):
    id: int
    product_id: int
    product_name: str
    days_inactive: int
    last_movement: Optional[datetime]
    is_dead_stock: bool
    flagged_at: Optional[datetime]

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────────────────────
# VERIFICATION REPORT
# ─────────────────────────────────────────────────────────────
class VerificationReportOut(BaseModel):
    id: int
    invoice_id: int
    invoice_number: Optional[str] = None
    total_expected: int
    total_detected: int
    total_missing: int
    total_extra: int
    status: str
    notes: Optional[str]
    generated_at: datetime

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────────────────────
# DASHBOARD
# ─────────────────────────────────────────────────────────────
class DashboardStats(BaseModel):
    total_products: int
    total_invoices: int
    total_verified: int
    active_inventory_value: int
    dead_stock_count: int
    expiring_soon_count: int
    expired_count: int
    pending_verifications: int



# ─────────────────────────────────────────────────────────────
# COPILOT
# ─────────────────────────────────────────────────────────────

class CopilotMessage(BaseModel):
    role: str
    content: str


class CopilotChatRequest(BaseModel):
    messages: List[CopilotMessage]
    context: Optional[Dict[str, Any]] = None


class CopilotChatResponse(BaseModel):
    reply: str
    intent: Optional[str] = None
    suggested_actions: List[Any] = Field(default_factory=list)


class CopilotActionRequest(BaseModel):
    action: str
    payload: Optional[Dict[str, Any]] = Field(default_factory=dict)


class CopilotContextResponse(BaseModel):
    total_products: int
    low_stock_count: int
    expiring_soon_count: int
    expired_count: int
    dead_stock_count: int
    pending_invoices: int
    generated_at: str


class BarcodeActivateRequest(BaseModel):
    barcode_record_id: int
    quantity: int


class BarcodeActivateResponse(BaseModel):
    success: bool
    product_name: str
    invoice_item_id: int