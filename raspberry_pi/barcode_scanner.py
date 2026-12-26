#!/usr/bin/env python3
"""
raspberry_pi/barcode_scanner.py
─────────────────────────────────
Continuously reads barcodes from the Pi Camera and
POSTs each new scan to the FastAPI backend.

Usage:
    python barcode_scanner.py --api http://192.168.1.100:8000/api
"""
import argparse, os, sys, time, io
import cv2
import requests
from PIL import Image
try:
    from pyzbar import pyzbar
except ImportError:
    print("[ERROR] pyzbar not installed: pip install pyzbar")
    sys.exit(1)

parser = argparse.ArgumentParser()
parser.add_argument("--api",      default="http://localhost:8000/api")
parser.add_argument("--camera",   type=int, default=0)
parser.add_argument("--token",    default="")
parser.add_argument("--headless", action="store_true")
args = parser.parse_args()

TOKEN   = args.token or os.getenv("API_TOKEN", "")
HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}

if not TOKEN:
    try:
        r = requests.post(f"{args.api}/auth/login",
                          json={"username":"admin","password":"admin123"}, timeout=5)
        r.raise_for_status()
        TOKEN = r.json()["access_token"]
        HEADERS["Authorization"] = f"Bearer {TOKEN}"
        print("[INFO] Authenticated")
    except Exception as e:
        print(f"[ERROR] Auth: {e}"); sys.exit(1)

cap = cv2.VideoCapture(args.camera)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

seen = set()   # Avoid duplicate scans within session

print("[INFO] Barcode scanner running — press Q to quit")
try:
    while True:
        ret, frame = cap.read()
        if not ret: time.sleep(0.05); continue

        decoded = pyzbar.decode(Image.fromarray(frame[:,:,::-1]))
        for obj in decoded:
            val = obj.data.decode("utf-8","ignore").strip()
            if val in seen: continue
            seen.add(val)
            print(f"[SCAN] {obj.type}: {val}")

            _, buf = cv2.imencode(".jpg", frame)
            try:
                r = requests.post(
                    f"{args.api}/barcode/scan",
                    headers=HEADERS,
                    files={"file": ("barcode.jpg", buf.tobytes(), "image/jpeg")},
                    timeout=8,
                )
                if r.status_code == 201:
                    print(f"[OK]   Saved {len(r.json())} record(s)")
                else:
                    print(f"[WARN] {r.status_code}: {r.text[:60]}")
            except Exception as e:
                print(f"[ERROR] {e}")

        if not args.headless:
            for obj in decoded:
                pts = [(p.x, p.y) for p in obj.polygon]
                for i in range(len(pts)):
                    cv2.line(frame, pts[i], pts[(i+1)%len(pts)], (0,255,0), 2)
            cv2.imshow("Barcode Scanner", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"): break

except KeyboardInterrupt: pass
finally:
    cap.release()
    cv2.destroyAllWindows()
    print("[INFO] Done")
