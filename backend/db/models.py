"""
db/models.py
SQLAlchemy ORM models for all database tables.
Each class maps 1-to-1 with a SQLite table.
"""
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, DateTime, Boolean,
    ForeignKey, Text, Date
)
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()


# ─────────────────────────────────────────────────────────────
# USERS
# ─────────────────────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    email = Column(String(120), unique=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    role = Column(String(20), default="operator")   # admin | operator
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


# ─────────────────────────────────────────────────────────────
# PRODUCTS
# ─────────────────────────────────────────────────────────────
class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    category = Column(String(50))
    brand = Column(String(100), nullable=True)
    barcode = Column(String, unique=True, nullable=True)
    weight = Column(String(50), nullable=True)
    image_url = Column(String, nullable=True)
    unit_type = Column(String, default="pcs")
    current_stock = Column(Integer, default=0)
    last_sold_date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    invoice_items = relationship("InvoiceItem", back_populates="product")
    detections = relationship("Detection", back_populates="product")
    snapshots = relationship("Snapshot", back_populates="product")
    barcode_records = relationship("BarcodeRecord", back_populates="product")
    dead_stock = relationship("DeadStock", back_populates="product", uselist=False)

class ProductCatalog(Base):
    __tablename__ = "product_catalog"

    id = Column(Integer, primary_key=True, index=True)

    ean_code = Column(String(50), unique=True, index=True)

    sku_name = Column(String(500))

    brand = Column(String(200))

    category = Column(String(200))

    sub_category = Column(String(200))

    sub_sub_category = Column(String(200))

    sku_size = Column(String(100))

    mrp = Column(Float, nullable=True)

    image_url = Column(Text, nullable=True)

    product_link = Column(Text, nullable=True)

    description = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
# ─────────────────────────────────────────────────────────────
# INVOICES
# ─────────────────────────────────────────────────────────────
class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(Integer, primary_key=True, index=True)
    invoice_number = Column(String(50), unique=True, nullable=False)
    supplier_name = Column(String(100))
    image_path = Column(String, nullable=True)   # uploaded invoice image
    status = Column(String(20), default="pending")  # pending|verified|partial|failed
    created_at = Column(DateTime, default=datetime.utcnow)
    verified_at = Column(DateTime, nullable=True)

    items = relationship("InvoiceItem", back_populates="invoice", cascade="all, delete-orphan")
    verification_report = relationship("VerificationReport", back_populates="invoice", uselist=False)


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    product_name = Column(String(100), nullable=False)
    expected_qty = Column(Integer, nullable=False)
    detected_qty = Column(Integer, default=0)
    status = Column(String(20), default="pending")   # pending|verified|missing|extra
    is_active = Column(Boolean, default=False)          # currently being unloaded
    is_paused = Column(Boolean, default=False)

    invoice = relationship("Invoice", back_populates="items")
    product = relationship("Product", back_populates="invoice_items")


# ─────────────────────────────────────────────────────────────
# DETECTIONS (per frame / per crossing event)
# ─────────────────────────────────────────────────────────────
class Detection(Base):
    __tablename__ = "detections"

    id = Column(Integer, primary_key=True, index=True)
    invoice_item_id = Column(Integer, ForeignKey("invoice_items.id"), nullable=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    product_name = Column(String(100))
    confidence = Column(Float)
    bbox_x1 = Column(Float)
    bbox_y1 = Column(Float)
    bbox_x2 = Column(Float)
    bbox_y2 = Column(Float)
    frame_id = Column(Integer)
    crossed_line = Column(Boolean, default=False)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=True)
    detected_at = Column(DateTime, default=datetime.utcnow)

    product = relationship("Product", back_populates="detections")
    snapshot = relationship("Snapshot", foreign_keys=[snapshot_id])


# ─────────────────────────────────────────────────────────────
# SNAPSHOTS
# ─────────────────────────────────────────────────────────────
class Snapshot(Base):
    __tablename__ = "snapshots"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    product_name = Column(String(100))
    image_path = Column(String, nullable=False)
    invoice_item_id = Column(Integer, ForeignKey("invoice_items.id"), nullable=True)
    captured_at = Column(DateTime, default=datetime.utcnow)

    product = relationship("Product", back_populates="snapshots")


# ─────────────────────────────────────────────────────────────
# BARCODE RECORDS
# ─────────────────────────────────────────────────────────────
class BarcodeRecord(Base):
    __tablename__ = "barcode_records"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    barcode_value = Column(String(100), nullable=False)
    barcode_type = Column(String(30))           # EAN13, QR, CODE128, etc.
    product_name = Column(String(100))
    brand = Column(String(100), nullable=True)
    category = Column(String(200), nullable=True)
    weight = Column(String(50), nullable=True)
    batch_number = Column(String(50))
    manufacturing_date = Column(Date, nullable=True)
    expiry_date = Column(Date, nullable=True)
    image_path = Column(String, nullable=True)
    image_url = Column(String, nullable=True)
    scanned_at = Column(DateTime, default=datetime.utcnow)

    product = relationship("Product", back_populates="barcode_records")
    expiry_alerts = relationship("ExpiryAlert", back_populates="barcode_record")


# ─────────────────────────────────────────────────────────────
# EXPIRY ALERTS
# ─────────────────────────────────────────────────────────────
class ExpiryAlert(Base):
    __tablename__ = "expiry_alerts"

    id = Column(Integer, primary_key=True, index=True)
    barcode_record_id = Column(Integer, ForeignKey("barcode_records.id"), nullable=False)
    product_name = Column(String(100))
    expiry_date = Column(Date, nullable=False)
    days_remaining = Column(Integer)
    alert_type = Column(String(20))   # active | expiring_soon | expired
    is_resolved = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    barcode_record = relationship("BarcodeRecord", back_populates="expiry_alerts")


# ─────────────────────────────────────────────────────────────
# DEAD STOCK
# ─────────────────────────────────────────────────────────────
class DeadStock(Base):
    __tablename__ = "dead_stock"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), unique=True, nullable=False)
    days_inactive = Column(Integer, default=0)
    last_movement = Column(DateTime, nullable=True)
    is_dead_stock = Column(Boolean, default=False)
    flagged_at = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)

    product = relationship("Product", back_populates="dead_stock")


# ─────────────────────────────────────────────────────────────
# VERIFICATION REPORTS
# ─────────────────────────────────────────────────────────────
class VerificationReport(Base):
    __tablename__ = "verification_reports"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), unique=True, nullable=False)
    total_expected = Column(Integer, default=0)
    total_detected = Column(Integer, default=0)
    total_missing = Column(Integer, default=0)
    total_extra = Column(Integer, default=0)
    status = Column(String(20), default="pending")  # verified|partial|failed
    notes = Column(Text, nullable=True)
    generated_at = Column(DateTime, default=datetime.utcnow)

    invoice = relationship("Invoice", back_populates="verification_report")


class VerificationSession(Base):
    __tablename__ = "verification_sessions"

    id = Column(Integer, primary_key=True)

    invoice_id = Column(Integer, ForeignKey("invoices.id"))

    active_invoice_item_id = Column(Integer, ForeignKey("invoice_items.id"))

    barcode_record_id = Column(Integer, ForeignKey("barcode_records.id"))

    status = Column(String(30), default="active")

    created_at = Column(DateTime, default=datetime.utcnow)


class ProductMemory(Base):

    __tablename__ = "product_memory"

    id = Column(Integer, primary_key=True)

    product_name = Column(String(200))

    image_path = Column(Text)

    source = Column(String(50))

    confidence = Column(Float)

    created_at = Column(DateTime, default=datetime.utcnow)