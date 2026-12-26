"""
Alembic migration: Add snapshot memory and embeddings support
Run: alembic upgrade head
"""

from sqlalchemy import (
    Column, Integer, String, Float, DateTime, LargeBinary, 
    Boolean, ForeignKey, Text, JSON, Index, UniqueConstraint
)
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()

# ============ NEW TABLES ============

class SnapshotFrame(Base):
    """Store raw frames with metadata for auto-learning"""
    __tablename__ = 'snapshot_frames'
    
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey('products.id'), nullable=True)
    frame_data = Column(LargeBinary, nullable=False)  # JPEG compressed
    embedding = Column(LargeBinary, nullable=True)  # 512-dim float32 CLIP embedding
    confidence = Column(Float, default=0.0)
    yolo_class = Column(String(100), nullable=True)
    barcode = Column(String(100), nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    camera_source = Column(String(50))  # 'webcam', 'rpi_camera', 'usb_camera'
    is_labeled = Column(Boolean, default=False)
    quality_score = Column(Float, default=0.0)  # 0-1, blur detection, brightness
    
    __table_args__ = (
        Index('idx_product_timestamp', 'product_id', 'timestamp'),
        Index('idx_unlabeled_recent', 'is_labeled', 'timestamp'),
    )


class ProductEmbedding(Base):
    """CLIP embeddings for each product in catalog"""
    __tablename__ = 'product_embeddings'
    
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey('products.id'), unique=True, nullable=False)
    embedding = Column(LargeBinary, nullable=False)  # 512-dim float32
    model_version = Column(String(50), default='clip-vit-base-patch32')
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_valid = Column(Boolean, default=True)


class UnknownProduct(Base):
    """Track products not found in catalog"""
    __tablename__ = 'unknown_products'
    
    id = Column(Integer, primary_key=True)
    sample_frame_id = Column(Integer, ForeignKey('snapshot_frames.id'))
    embedding = Column(LargeBinary, nullable=True)
    confidence = Column(Float)
    last_seen = Column(DateTime, default=datetime.utcnow)
    occurrence_count = Column(Integer, default=1)
    status = Column(String(50), default='pending')  # pending, confirmed, false_positive
    manual_product_id = Column(Integer, ForeignKey('products.id'), nullable=True)
    
    __table_args__ = (
        Index('idx_unknown_recent', 'last_seen'),
    )


class InvoiceItem(Base):
    """Enhanced invoice tracking for verification"""
    __tablename__ = 'invoice_items'
    
    id = Column(Integer, primary_key=True)
    invoice_id = Column(String(100), nullable=False)
    product_id = Column(Integer, ForeignKey('products.id'))
    expected_quantity = Column(Integer)
    counted_quantity = Column(Integer, default=0)
    verified = Column(Boolean, default=False)
    verification_timestamp = Column(DateTime, nullable=True)
    confidence_score = Column(Float, default=0.0)
    snapshot_ids = Column(JSON, default=list)  # List of snapshot_frames IDs used for counting
    barcode_verified = Column(Boolean, default=False)
    
    __table_args__ = (
        Index('idx_invoice_id', 'invoice_id'),
    )


class EmbeddingIndex(Base):
    """Track FAISS index versions and rebuild status"""
    __tablename__ = 'embedding_indices'
    
    id = Column(Integer, primary_key=True)
    index_name = Column(String(100), unique=True)  # 'catalog_index', 'snapshot_index'
    index_data = Column(LargeBinary)  # Serialized FAISS index
    product_ids_map = Column(LargeBinary)  # Pickle of np.array mapping index positions to product_ids
    total_embeddings = Column(Integer, default=0)
    last_rebuilt = Column(DateTime, default=datetime.utcnow)
    version = Column(Integer, default=1)
    metadata = Column(JSON, default=dict)


class CameraCalibration(Base):
    """Camera-specific calibration data"""
    __tablename__ = 'camera_calibrations'
    
    id = Column(Integer, primary_key=True)
    camera_source = Column(String(50), unique=True)  # 'rpi_camera', 'usb_camera', 'webcam'
    resolution = Column(String(20))  # '1920x1080'
    focal_length = Column(Float, nullable=True)
    distortion_coefficients = Column(JSON, nullable=True)
    last_calibrated = Column(DateTime)
    is_active = Column(Boolean, default=True)


# ============ MODIFIED EXISTING TABLES ============

class Product(Base):
    """Original products table - ADD these columns"""
    __tablename__ = 'products'
    
    # Existing columns...
    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    sku = Column(String(100), unique=True, nullable=False)
    barcode = Column(String(100), index=True)
    category = Column(String(100))
    
    # NEW COLUMNS
    has_embedding = Column(Boolean, default=False)  # Quick check if embeddings exist
    embedding_quality = Column(Float, default=0.0)  # Quality of the embedding
    snapshot_count = Column(Integer, default=0)  # Number of snapshots for this product
    last_seen = Column(DateTime, nullable=True)
    detection_count = Column(Integer, default=0)  # Total detections


# SQL Migration Script (Run this directly)
MIGRATION_SQL = """
-- Add columns to products table
ALTER TABLE products ADD COLUMN has_embedding BOOLEAN DEFAULT FALSE;
ALTER TABLE products ADD COLUMN embedding_quality FLOAT DEFAULT 0.0;
ALTER TABLE products ADD COLUMN snapshot_count INTEGER DEFAULT 0;
ALTER TABLE products ADD COLUMN last_seen DATETIME;
ALTER TABLE products ADD COLUMN detection_count INTEGER DEFAULT 0;

-- Create snapshot_frames table
CREATE TABLE IF NOT EXISTS snapshot_frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER,
    frame_data BLOB NOT NULL,
    embedding BLOB,
    confidence FLOAT DEFAULT 0.0,
    yolo_class TEXT,
    barcode TEXT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    camera_source TEXT,
    is_labeled BOOLEAN DEFAULT FALSE,
    quality_score FLOAT DEFAULT 0.0,
    FOREIGN KEY (product_id) REFERENCES products(id),
    UNIQUE(timestamp, camera_source)
);
CREATE INDEX idx_product_timestamp ON snapshot_frames(product_id, timestamp);
CREATE INDEX idx_unlabeled_recent ON snapshot_frames(is_labeled, timestamp);
CREATE INDEX idx_quality_recent ON snapshot_frames(quality_score DESC, timestamp DESC);

-- Create product_embeddings table
CREATE TABLE IF NOT EXISTS product_embeddings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER UNIQUE NOT NULL,
    embedding BLOB NOT NULL,
    model_version TEXT DEFAULT 'clip-vit-base-patch32',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    is_valid BOOLEAN DEFAULT TRUE,
    FOREIGN KEY (product_id) REFERENCES products(id)
);

-- Create unknown_products table
CREATE TABLE IF NOT EXISTS unknown_products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_frame_id INTEGER,
    embedding BLOB,
    confidence FLOAT,
    last_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
    occurrence_count INTEGER DEFAULT 1,
    status TEXT DEFAULT 'pending',
    manual_product_id INTEGER,
    FOREIGN KEY (sample_frame_id) REFERENCES snapshot_frames(id),
    FOREIGN KEY (manual_product_id) REFERENCES products(id)
);
CREATE INDEX idx_unknown_recent ON unknown_products(last_seen DESC);
CREATE INDEX idx_unknown_status ON unknown_products(status);

-- Create invoice_items table
CREATE TABLE IF NOT EXISTS invoice_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL,
    product_id INTEGER,
    expected_quantity INTEGER,
    counted_quantity INTEGER DEFAULT 0,
    verified BOOLEAN DEFAULT FALSE,
    verification_timestamp DATETIME,
    confidence_score FLOAT DEFAULT 0.0,
    snapshot_ids JSON DEFAULT '[]',
    barcode_verified BOOLEAN DEFAULT FALSE,
    FOREIGN KEY (product_id) REFERENCES products(id)
);
CREATE INDEX idx_invoice_id ON invoice_items(invoice_id);

-- Create embedding_indices table
CREATE TABLE IF NOT EXISTS embedding_indices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    index_name TEXT UNIQUE,
    index_data BLOB,
    product_ids_map BLOB,
    total_embeddings INTEGER DEFAULT 0,
    last_rebuilt DATETIME DEFAULT CURRENT_TIMESTAMP,
    version INTEGER DEFAULT 1,
    metadata JSON DEFAULT '{}'
);

-- Create camera_calibrations table
CREATE TABLE IF NOT EXISTS camera_calibrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_source TEXT UNIQUE,
    resolution TEXT,
    focal_length REAL,
    distortion_coefficients JSON,
    last_calibrated DATETIME,
    is_active BOOLEAN DEFAULT TRUE
);
"""
