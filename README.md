# Smart Inventory & Stock Management System
### Real-Time IoT Computer Vision — Complete Production Project

---

## Project Overview

A full-stack AI-powered inventory verification and stock management system using:
- **YOLOv8** for real-time product detection
- **EasyOCR** for invoice text extraction
- **pyzbar** for barcode/QR scanning
- **FastAPI** backend with async SQLite
- **React.js** frontend dashboard
- **Raspberry Pi 4** + Camera Module for live detection

---

## Folder Structure

```
smart-inventory/
├── backend/
│   ├── main.py                         # FastAPI app entry point
│   ├── requirements.txt
│   ├── .env
│   ├── core/
│   │   ├── config.py                   # Settings (pydantic-settings)
│   │   ├── security.py                 # JWT + password hashing
│   │   └── logger.py                   # Loguru setup
│   ├── db/
│   │   ├── models.py                   # SQLAlchemy ORM models
│   │   └── database.py                 # Async engine + session
│   ├── models/
│   │   └── schemas.py                  # Pydantic request/response schemas
│   ├── services/
│   │   ├── ocr/ocr_service.py          # EasyOCR invoice processing
│   │   ├── cv/detection_service.py     # YOLOv8 + tracking + line crossing
│   │   ├── barcode/barcode_service.py  # pyzbar barcode decoding
│   │   └── inventory/inventory_service.py # Dead stock + expiry logic
│   ├── api/
│   │   ├── deps.py                     # Auth dependency
│   │   └── routes/
│   │       ├── auth.py
│   │       ├── invoices.py
│   │       ├── detection.py
│   │       ├── barcode.py
│   │       └── inventory.py
│   ├── snapshots/                      # Auto-created: product snapshots
│   ├── uploads/                        # Auto-created: invoice images
│   └── logs/                           # Auto-created: rotating logs
│
├── frontend/
│   ├── index.html
│   ├── vite.config.js
│   ├── tailwind.config.js
│   └── src/
│       ├── main.jsx
│       ├── App.jsx
│       ├── styles/globals.css
│       ├── store/AuthContext.jsx
│       ├── services/api.js
│       └── pages/
│           ├── LoginPage.jsx
│           ├── DashboardPage.jsx
│           ├── InvoicePage.jsx
│           ├── VerificationPage.jsx
│           ├── BarcodePage.jsx
│           ├── ExpiryPage.jsx
│           ├── DeadStockPage.jsx
│           ├── ReportsPage.jsx
│           └── ProductsPage.jsx
│
├── raspberry_pi/
│   ├── camera_client.py                # Frame sender + live count display
│   ├── barcode_scanner.py              # Continuous barcode scanner
│   └── requirements_rpi.txt
│
└── README.md
```

---

## Database Schema (ER Summary)

```
Users ──────────────────────────────────── (auth only)

Invoices ──1────∞── InvoiceItems ──∞────1── Products
                         │
                    ∞    │    ∞
                 Detections   Snapshots

BarcodeRecords ──1────∞── ExpiryAlerts
Products ──1────1── DeadStock
Invoices ──1────1── VerificationReports
```

**Tables:** Users, Products, Invoices, InvoiceItems, Detections,
Snapshots, BarcodeRecords, ExpiryAlerts, DeadStock, VerificationReports

---

## Installation

### 1. Backend

```bash
cd smart-inventory/backend

# Create virtual environment
python3 -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Copy and edit env
cp .env .env.local
# Edit .env: set SECRET_KEY, YOLO_MODEL_PATH, etc.

# Place your trained YOLO model at:
# backend/runs/detect/train/weights/best.pt

# Start server
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Backend API docs: http://localhost:8000/api/docs

### 2. Frontend

```bash
cd smart-inventory/frontend

# Install dependencies
npm install

# Start dev server
npm run dev
# → http://localhost:3000

# Production build
npm run build
```

### 3. Raspberry Pi Setup

```bash
# On the Raspberry Pi
sudo apt update
sudo apt install -y python3-pip libzbar0 libopencv-dev

cd smart-inventory/raspberry_pi
pip3 install -r requirements_rpi.txt

# Enable camera
sudo raspi-config
# → Interface Options → Camera → Enable

# Run camera client (replace IP and item ID)
python3 camera_client.py \
  --api http://192.168.1.100:8000/api \
  --item-id 1 \
  --fps 5

# Run barcode scanner
python3 barcode_scanner.py \
  --api http://192.168.1.100:8000/api \
  --headless
```

---

## API Reference

### Authentication
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | /api/auth/register | Register user |
| POST | /api/auth/login | Login → JWT token |
| GET  | /api/auth/me | Current user |

### Invoices
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | /api/invoices/upload-ocr | OCR only (preview) |
| POST | /api/invoices/upload-save | OCR + save invoice |
| POST | /api/invoices/manual | Create manual invoice |
| GET  | /api/invoices/ | List invoices |
| GET  | /api/invoices/{id} | Get invoice |

### Detection & Verification
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET  | /api/detection/live-status/{id} | Live count status |
| POST | /api/detection/activate/{item_id} | Activate product |
| POST | /api/detection/switch-product | Switch active product |
| POST | /api/detection/process-frame/{item_id} | Submit camera frame |
| POST | /api/detection/finalize/{invoice_id} | Generate report |
| GET  | /api/detection/reports/all | List all reports |

### Barcode
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | /api/barcode/scan | Scan barcode image |
| POST | /api/barcode/manual | Manual entry |
| GET  | /api/barcode/ | List records |

### Inventory
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET  | /api/inventory/dashboard | Dashboard stats |
| GET  | /api/inventory/products | List products |
| POST | /api/inventory/products | Create product |
| POST | /api/inventory/expiry/run-check | Run expiry check |
| GET  | /api/inventory/expiry/alerts | List expiry alerts |
| POST | /api/inventory/dead-stock/run-analysis | Run dead stock |
| GET  | /api/inventory/dead-stock | List dead stock |

---

## Feature Workflow

### Feature 1 — Invoice OCR
1. Go to **Invoices** page
2. Click **OCR Upload**
3. Drop invoice image → system extracts product names + quantities
4. Review extracted items → enter invoice number → **Save Invoice**

### Feature 2 — Real-Time Verification
1. Go to **Live Verification** page
2. Select a pending invoice
3. Click **Activate** on the first product
4. Start RPi camera client pointing to that item ID
5. Products crossing the virtual line are counted automatically
6. When done → **Finalize Invoice** → report generated

### Feature 3 — Dynamic Product Switching
1. During verification, click **Switch** on a different product
2. System saves current count, activates new product
3. RPi auto-switches detection class
4. Resume paused product later via **Switch** again

### Feature 4 — Snapshots
- Saved automatically to `backend/snapshots/<product_name>/`
- Timestamped JPEG crops of detected items at line crossing
- Accessible via `/snapshots/` static URL

### Feature 5 — Barcode Scanning
1. Go to **Barcode Scanner** page
2. Drop barcode image OR run `barcode_scanner.py` on RPi
3. System decodes: product name, batch, mfg date, expiry date
4. Records stored and linked to products

### Feature 6 — Expiry Tracking
1. Barcode records with expiry dates are monitored
2. Click **Run Expiry Check** or call the API
3. Alerts created for products expiring within 30 days
4. View Expired / Expiring Soon tabs with resolve option

### Feature 7 — Dead Stock Analysis
1. Click **Run Analysis** on Dead Stock page
2. Products not sold in 30+ days are flagged
3. Chart shows days inactive per product
4. Orange = dead stock, Grey = active

### Feature 8 — Admin Dashboard
- Total products, invoices, verified deliveries
- Active stock units, dead stock count
- Expiring soon / expired counts
- Bar chart of recent verification reports
- Pie chart of stock overview
- Quick action buttons

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| DATABASE_URL | sqlite+aiosqlite:///./smart_inventory.db | DB connection |
| SECRET_KEY | change-me | JWT signing key |
| YOLO_MODEL_PATH | backend/models/yolov8n.pt | YOLO model |
| SNAPSHOT_DIR | ./snapshots | Snapshot storage path |
| DEAD_STOCK_THRESHOLD_DAYS | 30 | Days before flagging |
| EXPIRY_ALERT_DAYS | 30 | Days before expiry alert |
| ALLOWED_ORIGINS | http://localhost:3000 | CORS origins |

---

## Testing Guide

### Backend Tests
```bash
# Health check
curl http://localhost:8000/api/health

# Login
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123"}'

# Create invoice
TOKEN="<your_token>"
curl -X POST http://localhost:8000/api/invoices/manual \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"invoice_number":"TEST-001","items":[{"product_name":"Coca Cola","expected_qty":10}]}'

# Run dead stock analysis
curl -X POST http://localhost:8000/api/inventory/dead-stock/run-analysis \
  -H "Authorization: Bearer $TOKEN"
```

### Frontend Tests
1. Login: admin / admin123
2. Create invoice (manual)
3. Go to Live Verification → select invoice → activate item
4. Simulate detection by calling process-frame API with test image
5. Finalize invoice → check Reports page

---

## Deployment (Production)

### Backend with systemd
```bash
# /etc/systemd/system/smart-inventory.service
[Unit]
Description=Smart Inventory API
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/opt/smart-inventory/backend
Environment="PATH=/opt/smart-inventory/venv/bin"
ExecStart=/opt/smart-inventory/venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 --workers 2
Restart=always

[Install]
WantedBy=multi-user.target
```

### Frontend with Nginx
```nginx
server {
    listen 80;
    root /var/www/smart-inventory/dist;
    index index.html;

    location / { try_files $uri $uri/ /index.html; }

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
    }
    location /snapshots/ { proxy_pass http://127.0.0.1:8000; }
    location /uploads/   { proxy_pass http://127.0.0.1:8000; }
}
```

---

## Default Credentials
- **Username:** admin
- **Password:** admin123
- **⚠ Change in production via /api/auth/register**

---

*Built with FastAPI + React + YOLOv8 + EasyOCR + pyzbar + Raspberry Pi 4*

## Detection model

By default the app uses the pretrained YOLOv8n COCO model and detects only bottles, cups and books.
It does not recognise specific packaged products.
Set `YOLO_MODEL_PATH` to use a custom model. `backend/models/best.pt` is an early experiment that does not detect reliably.
