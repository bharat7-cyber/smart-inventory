"""
api/routes/mobile_camera.py

Routes served exclusively to the phone and to the desktop session-management API.
The MJPEG relay itself lives in detection.py (GET /api/detection/video-feed?
camera_type=mobile&session_id=X) so the desktop VerificationPage only ever
talks to the same video-feed endpoint it already uses for laptop and Pi.

Route map
─────────
  GET  /api/mobile-camera/page?session={id}
       → HTML page served to the phone; captures camera via getUserMedia,
         POSTs JPEG frames to /ingest/{session_id}

  POST /api/mobile-camera/session
       → Desktop calls this to create a session; receives { session_id }
         and the QR URL to show in the pairing overlay.

  DELETE /api/mobile-camera/session/{session_id}
       → Desktop calls this when closing the mobile feed.

  GET  /api/mobile-camera/session/{session_id}/status
       → Lightweight poll: { active, frame_count, last_seen_ago_s }

  POST /api/mobile-camera/ingest/{session_id}
       → Phone posts raw JPEG bytes (multipart or raw body).
         Backend runs YOLO + mismatch annotation on the frame,
         then stores the annotated JPEG in mobile_relay_store.
"""

from __future__ import annotations

import io
import time
import uuid
from typing import Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Query
from fastapi.responses import HTMLResponse, JSONResponse
from PIL import Image

from core.logger import logger
from services.cv.mobile_relay_store import mobile_relay_store
from services.cv.detection_service import detection_service

router = APIRouter(prefix="/mobile-camera", tags=["Mobile Camera"])


# ─────────────────────────────────────────────────────────────────────────────
# 1.  Phone-facing HTML page
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/page", response_class=HTMLResponse, include_in_schema=False)
async def mobile_camera_page(session: str = Query("")):
    """
    Minimal self-contained HTML page that:
      • asks the phone for camera permission (rear camera preferred)
      • captures frames at ~15 fps using a hidden <canvas>
      • POSTs each frame as a JPEG blob to /api/mobile-camera/ingest/{session}
    No React, no bundler — loads in any mobile browser instantly.
    """
    if not session:
        return HTMLResponse("<h2>No session ID provided.</h2>", status_code=400)

    ingest_url = f"/api/mobile-camera/ingest/{session}"

    html = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
  <title>Smart Inventory — Mobile Camera</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: #0a0e14;
      color: #e2e8f0;
      font-family: 'Courier New', monospace;
      display: flex;
      flex-direction: column;
      align-items: center;
      min-height: 100vh;
    }}
    #header {{
      width: 100%;
      padding: 12px 16px;
      background: rgba(0,229,255,0.07);
      border-bottom: 1px solid #1e2a3a;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    #header .title {{ font-size: 13px; font-weight: bold; color: #00E5FF; letter-spacing: 1px; }}
    #status-bar {{
      width: 100%;
      padding: 8px 16px;
      font-size: 11px;
      display: flex;
      align-items: center;
      gap: 8px;
      background: #0d1117;
      border-bottom: 1px solid #1e2a3a;
    }}
    #dot {{
      width: 8px; height: 8px; border-radius: 50%;
      background: #f6ad55;
      animation: pulse 1.4s ease-in-out infinite;
    }}
    #dot.live {{ background: #68d391; }}
    @keyframes pulse {{ 0%,100%{{opacity:1}} 50%{{opacity:.3}} }}
    #video-wrap {{
      width: 100%;
      flex: 1;
      position: relative;
      background: #000;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    video {{ width: 100%; max-height: 70vh; object-fit: cover; }}
    canvas {{ display: none; }}
    #stats {{
      width: 100%;
      padding: 10px 16px;
      font-size: 11px;
      color: #718096;
      background: #0a0e14;
      display: flex;
      gap: 16px;
      flex-wrap: wrap;
    }}
    #stats span {{ color: #a0aec0; }}
    #err {{
      color: #fc8181;
      padding: 20px;
      text-align: center;
      font-size: 13px;
      display: none;
    }}
    #session-tag {{
      font-size: 10px;
      color: #4a5568;
      letter-spacing: 1px;
    }}
  </style>
</head>
<body>
  <div id="header">
    <span class="title">📦 SMART INVENTORY</span>
    <span id="session-tag">SESSION: {session[:8].upper()}</span>
  </div>

  <div id="status-bar">
    <span id="dot"></span>
    <span id="status-text">Initialising camera…</span>
  </div>

  <div id="video-wrap">
    <video id="v" autoplay playsinline muted></video>
    <canvas id="c"></canvas>
    <div id="err"></div>
  </div>

  <div id="stats">
    <div>Frames sent: <span id="fc">0</span></div>
    <div>Last latency: <span id="lat">—</span></div>
    <div>FPS: <span id="fps-disp">0</span></div>
    <div>Errors: <span id="errc">0</span></div>
  </div>

  <script>
    const INGEST_URL = "{ingest_url}";
    const TARGET_FPS = 15;
    const FRAME_INTERVAL_MS = 1000 / TARGET_FPS;
    const JPEG_QUALITY = 0.70;

    const video   = document.getElementById('v');
    const canvas  = document.getElementById('c');
    const ctx     = canvas.getContext('2d');
    const dot     = document.getElementById('dot');
    const statusT = document.getElementById('status-text');
    const errDiv  = document.getElementById('err');
    const fcEl    = document.getElementById('fc');
    const latEl   = document.getElementById('lat');
    const fpsEl   = document.getElementById('fps-disp');
    const errcEl  = document.getElementById('errc');

    let frameCount = 0, errCount = 0, sending = false;
    let lastFpsTs = Date.now(), fpsFrames = 0;

    async function startCamera() {{
      try {{
        const stream = await navigator.mediaDevices.getUserMedia({{
          video: {{ facingMode: {{ ideal: 'environment' }}, width: {{ ideal: 1280 }}, height: {{ ideal: 720 }} }},
          audio: false,
        }});
        video.srcObject = stream;
        await video.play();
        statusT.textContent = 'Camera ready — streaming to server';
        dot.classList.add('live');
        startCapture();
      }} catch (e) {{
        errDiv.style.display = 'block';
        errDiv.textContent = 'Camera error: ' + e.message +
          '. Please allow camera access and reload.';
        statusT.textContent = 'Camera access denied';
      }}
    }}

    function startCapture() {{
      setInterval(captureAndSend, FRAME_INTERVAL_MS);
    }}

    async function captureAndSend() {{
      if (sending || video.readyState < 2) return;
      sending = true;
      try {{
        canvas.width  = video.videoWidth  || 640;
        canvas.height = video.videoHeight || 480;
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

        const blob = await new Promise(res =>
          canvas.toBlob(res, 'image/jpeg', JPEG_QUALITY)
        );
        if (!blob) return;

        const t0 = performance.now();
        const resp = await fetch(INGEST_URL, {{
          method: 'POST',
          headers: {{ 'Content-Type': 'image/jpeg' }},
          body: blob,
        }});
        const latMs = Math.round(performance.now() - t0);

        if (resp.ok) {{
          frameCount++;
          fcEl.textContent  = frameCount;
          latEl.textContent = latMs + ' ms';
        }} else {{
          errCount++;
          errcEl.textContent = errCount;
        }}

        // FPS calc
        fpsFrames++;
        const now = Date.now();
        if (now - lastFpsTs >= 1000) {{
          fpsEl.textContent = fpsFrames;
          fpsFrames = 0;
          lastFpsTs = now;
        }}
      }} catch(e) {{
        errCount++;
        errcEl.textContent = errCount;
      }} finally {{
        sending = false;
      }}
    }}

    startCamera();
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


# ─────────────────────────────────────────────────────────────────────────────
# 2.  Session management (called by the desktop VerificationPage via api.js)
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/session")
async def create_mobile_session(request: Request):
    """
    Desktop calls this to reserve a session slot before showing the QR code.
    Returns the session_id and the URL the phone should open.
    """
    session_id = str(uuid.uuid4())
    await mobile_relay_store.create_session(session_id)

    # Build the pairing URL — the phone needs the full origin so it can
    # reach the backend from a different device on the same network.
    origin = str(request.base_url).rstrip("/")
    pairing_url = f"{origin}/mobile-cam?session={session_id}"

    logger.info(f"[MobileCamera] Session created: {session_id}")
    return {"session_id": session_id, "pairing_url": pairing_url}


@router.delete("/session/{session_id}")
async def close_mobile_session(session_id: str):
    """Desktop calls this when the user closes the mobile feed."""
    await mobile_relay_store.close_session(session_id)
    logger.info(f"[MobileCamera] Session closed: {session_id}")
    return {"status": "closed", "session_id": session_id}


@router.get("/session/{session_id}/status")
async def mobile_session_status(session_id: str):
    """
    Lightweight endpoint the desktop polls every second to know whether
    the phone has connected and is sending frames.
    """
    session = mobile_relay_store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    idle = time.monotonic() - session.last_seen
    has_frame = session.latest_frame is not None
    # Consider "phone connected" once at least one frame has arrived
    phone_connected = has_frame and idle < 5.0
    return {
        "session_id":       session_id,
        "active":           session.active,
        "phone_connected":  phone_connected,
        "has_frame":        has_frame,
        "last_seen_ago_s":  round(idle, 1),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 3.  Frame ingest (called by the phone page's JavaScript)
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/ingest/{session_id}", status_code=200)
async def ingest_mobile_frame(session_id: str, request: Request):
    """
    Receives a raw JPEG body from the phone, runs YOLO + mismatch annotation
    on it (same pipeline as laptop/Pi), and stores the annotated JPEG in
    mobile_relay_store so the desktop MJPEG relay can serve it.

    The phone sends Content-Type: image/jpeg with the raw bytes as the body
    (not multipart) for minimum overhead.
    """
    session = mobile_relay_store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found or expired")

    # Read raw body
    img_bytes = await request.body()
    if not img_bytes:
        raise HTTPException(status_code=400, detail="Empty frame body")

    # Decode JPEG → OpenCV BGR
    try:
        np_arr = np.frombuffer(img_bytes, dtype=np.uint8)
        frame_bgr = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if frame_bgr is None:
            raise ValueError("cv2.imdecode returned None")
    except Exception as e:
        logger.warning(f"[MobileCamera] Bad frame from session {session_id}: {e}")
        raise HTTPException(status_code=400, detail=f"Invalid JPEG: {e}")

    # Run detection (same code path as laptop/Pi MJPEG stream)
    try:
        result = detection_service.process_frame(frame_bgr, save_snapshots=True)
    except Exception as e:
        logger.error(f"[MobileCamera] Detection error on session {session_id}: {e}")
        # On error, store the raw (unannotated) frame so the stream keeps flowing
        result = {"status": "error", "frame": frame_bgr}

    # Build annotated frame — mirrors detection_service.generate_mjpeg_stream logic
    if result.get("status") == "mismatch":
        annotated = frame_bgr.copy()
        cv2.rectangle(annotated, (0, 0), (frame_bgr.shape[1], frame_bgr.shape[0]), (0, 0, 255), 8)
        expected = result.get("invoice_product", "?").upper()
        detected = result.get("detected_product", "UNKNOWN").upper()
        score    = result.get("similarity_score", 0.0)
        cv2.putText(annotated, f"ALERT: EXPECTED {expected}",
                    (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2, cv2.LINE_AA)
        cv2.putText(annotated, f"DETECTED: {detected}  (score={score:.2f})",
                    (20, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2, cv2.LINE_AA)
    else:
        annotated = result.get("frame", frame_bgr)

    # Encode to JPEG
    ok, jpeg_buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise HTTPException(status_code=500, detail="Frame encode failed")

    # Store in relay store — wakes the MJPEG generator on the desktop side
    await mobile_relay_store.push_frame(session_id, jpeg_buf.tobytes())

    return {"status": "ok", "detection_status": result.get("status", "unknown")}
