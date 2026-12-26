#!/usr/bin/env python3
"""
raspberry_pi/camera_client.py
─────────────────────────────
Runs on the Raspberry Pi 4.
Captures frames from the Pi Camera Module, sends them to the FastAPI
backend for YOLO processing, and displays live count feedback.

Usage:
    python camera_client.py --api http://192.168.1.100:8000/api --item-id 3

Arguments:
    --api       Base URL of the FastAPI backend
    --item-id   The InvoiceItem ID currently being counted
    --camera    Camera index (default 0 for Pi Camera via libcamera)
    --fps       Target frames per second to send (default 5)
    --headless  Skip local display (for SSH sessions)
"""
import argparse
import time
import sys
import io
import requests
import cv2
from pathlib import Path

# ── Argument Parsing ──────────────────────────────────────────
parser = argparse.ArgumentParser(description="Smart Inventory — RPi Camera Client")
parser.add_argument("--api",       default="http://localhost:8000/api", help="Backend API base URL")
parser.add_argument("--item-id",   type=int, required=True,            help="InvoiceItem ID to count for")
parser.add_argument("--camera",    type=int, default=0,                help="Camera device index")
parser.add_argument("--fps",       type=int, default=5,                help="Frames per second to send")
parser.add_argument("--token",     default="",                         help="JWT token (or set API_TOKEN env var)")
parser.add_argument("--headless",  action="store_true",                help="Disable local OpenCV window")
args = parser.parse_args()

import os
TOKEN = args.token or os.getenv("API_TOKEN", "")

HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}
FRAME_INTERVAL = 1.0 / args.fps

# ── Authenticate if no token provided ────────────────────────
if not TOKEN:
    print("[INFO] No token provided — attempting login with defaults…")
    try:
        resp = requests.post(
            f"{args.api}/auth/login",
            json={"username": "admin", "password": "admin123"},
            timeout=5,
        )
        resp.raise_for_status()
        TOKEN = resp.json()["access_token"]
        HEADERS["Authorization"] = f"Bearer {TOKEN}"
        print("[INFO] Authenticated successfully")
    except Exception as e:
        print(f"[ERROR] Auth failed: {e}")
        sys.exit(1)


# ── Activate the target item ──────────────────────────────────
try:
    r = requests.post(f"{args.api}/detection/activate/{args.item_id}", headers=HEADERS, timeout=5)
    r.raise_for_status()
    print(f"[INFO] Activated item ID {args.item_id}")
except Exception as e:
    print(f"[WARN] Could not activate item: {e}")


# ── Camera Setup ──────────────────────────────────────────────
try:

    from picamera2 import (
        Picamera2
    )

    picam = Picamera2()

    picam.configure(
        picam.create_preview_configuration(
            main={
                "size": (640,480)
            }
        )
    )

    picam.start()

    PI_CAMERA = True

except:

    PI_CAMERA = False

    cap = cv2.VideoCapture(
        args.camera
    )
if not cap.isOpened():
    print(f"[ERROR] Cannot open camera {args.camera}")
    sys.exit(1)

cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
print(f"[INFO] Camera opened — streaming to {args.api} at {args.fps} FPS")

# ── Main Loop ─────────────────────────────────────────────────
last_send = 0.0
last_count = 0

try:
    while True:
        ret, frame = cap.read()
        if not ret:
            print("[WARN] Frame capture failed — retrying…")
            time.sleep(0.1)
            continue

        now = time.time()
        if now - last_send >= FRAME_INTERVAL:
            last_send = now

            # Encode as JPEG
            _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            jpeg_bytes = buf.tobytes()

            try:
                resp = requests.post(
                    f"{args.api}/detection/process-frame/{args.item_id}",
                    headers=HEADERS,
                    files={"file": ("frame.jpg", jpeg_bytes, "image/jpeg")},
                    timeout=10,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    count = data.get("count", 0)
                    expected = data.get("expected_qty", "?")
                    status = data.get("status", "")
                    if count != last_count:
                        print(f"[COUNT] {count}/{expected}  status={status}")
                        last_count = count

                    # Overlay count on local preview
                    if not args.headless:
                        cv2.putText(frame, f"Count: {count}/{expected}", (10, 30),
                                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0,255,0), 2)
                        cv2.putText(frame, f"Status: {status}", (10, 65),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255,255,0), 1)

                else:
                    print(f"[WARN] API returned {resp.status_code}: {resp.text[:80]}")

            except requests.exceptions.ConnectionError:
                print("[WARN] Cannot reach API — is the backend running?")
                time.sleep(1)
            except Exception as e:
                print(f"[ERROR] {e}")

        if not args.headless:
            cv2.imshow("Smart Inventory — RPi Feed", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                print("[INFO] Quit key pressed")
                break

except KeyboardInterrupt:
    print("\n[INFO] Interrupted by user")

finally:
    cap.release()
    if not args.headless:
        cv2.destroyAllWindows()
    print("[INFO] Camera released")
