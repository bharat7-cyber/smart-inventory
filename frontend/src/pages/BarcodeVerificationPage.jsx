/**
 * pages/BarcodeVerificationPage.jsx  (UPDATED)
 *
 * Summary of changes vs original:
 *   1. Import CAMERA_SOURCES.MOBILE + MobilePairingPanel.
 *   2. useCameraSource now also returns { webcamVideoRef, piImgRef,
 *      mobileImgRef, sessionId, pairingUrl } — we destructure them.
 *   3. The video-container renders all THREE source elements simultaneously
 *      (only the active one is visible) so refs are always attached to DOM
 *      nodes — preventing the "ref is null" race condition when switching.
 *   4. Mobile uses the same HTTP push → backend buffer → MJPEG re-stream
 *      pipeline as Raspberry Pi: the phone POSTs JPEG frames to
 *      /api/detection/mobile-push, the backend writes them into
 *      detection_service._mobile_buffer via update_mobile_buffer(), and this
 *      page displays them as a plain MJPEG <img> reading from
 *      /api/detection/video-feed?camera_type=mobile_buffer — no WebRTC,
 *      no getUserMedia, no peer connection of any kind.
 *   5. MobilePairingPanel is overlaid inside the container when MOBILE source
 *      is active and the stream is not yet live.
 *   6. TrackingControlPanel receives the three mobile-specific props.
 *   7. Everything else (frame-loop, YOLO, barcode, matrix, audit-ready) is
 *      100% unchanged.
 */

import React, { useState, useEffect, useRef, useMemo } from "react";
import { useMediaPipeTracking } from "../hooks/useMediaPipeTracking";
import {
  useCameraSource,
  CAMERA_SOURCES,
  DEFAULT_PI_STREAM_URL,
  getElementDimensions,
} from "../hooks/useCameraSource";
import TrackingOverlayCanvas from "../components/tracking/TrackingOverlayCanvas";
import TrackingControlPanel from "../components/tracking/TrackingControlPanel";
import MobilePairingPanel from "../components/tracking/MobilePairingPanel";

// ── ProductAuditMatrix (unchanged) ──────────────────────────────────────────
function ProductAuditMatrix({ snapshotHistory = [] }) {
  const defaultSnapshots = [
    { id: 1, label: "Industrial Gearbox",  conf: 0.94, tag: "Front View",    edgeColor: "#38a169", bgImg: "linear-gradient(135deg, #1a202c, #111827)" },
    { id: 2, label: "Industrial Gearbox",  conf: 0.89, tag: "Hand Occluded", edgeColor: "#38a169", bgImg: "linear-gradient(135deg, #2d3748, #1a202c)" },
    { id: 3, label: "Industrial Gearbox",  conf: 0.91, tag: "Low Light",     edgeColor: "#3182ce", bgImg: "linear-gradient(135deg, #111827, #030712)" },
    { id: 4, label: "Industrial Gearbox",  conf: 0.86, tag: "Rotated 45°",   edgeColor: "#e53e3e", bgImg: "linear-gradient(135deg, #1e1b4b, #2e1065)" },
    { id: 5, label: "Micro-Switch Pack",   conf: 0.99, tag: "Standard View", edgeColor: "#38a169", bgImg: "linear-gradient(135deg, #4a5568, #2d3748)" },
    { id: 6, label: "Micro-Switch Pack",   conf: 0.95, tag: "Operator Grip", edgeColor: "#4fd1c5", bgImg: "linear-gradient(135deg, #0f172a, #1e293b)" },
    { id: 7, label: "Micro-Switch Pack",   conf: 0.88, tag: "Motion Blur",   edgeColor: "#dd6b20", bgImg: "linear-gradient(135deg, #1c1917, #0c0a09)" },
    { id: 8, label: "Micro-Switch Pack",   conf: 0.92, tag: "Partial Crop",  edgeColor: "#3182ce", bgImg: "linear-gradient(135deg, #022c22, #000000)" },
  ];
  const displayItems = snapshotHistory.length > 0 ? snapshotHistory : defaultSnapshots;

  return (
    <div style={{ marginTop: "20px", background: "#1a202c", padding: "20px", borderRadius: "6px", border: "1px solid #2d3748" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "15px" }}>
        <div>
          <h3 style={{ margin: 0, fontSize: "15px", color: "#fff", fontWeight: "bold" }}>Multi-Context Product Model Verification Matrix</h3>
          <p style={{ margin: "4px 0 0 0", color: "#a0aec0", fontSize: "12px" }}>Real-time cross-validation history across alternative product exposure envelopes</p>
        </div>
        <span style={{ fontSize: "10px", background: "#2d3748", padding: "4px 8px", borderRadius: "4px", color: "#cbd5e0", fontFamily: "monospace" }}>
          MATRIX SIZE: {displayItems.length} FRAMES
        </span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: "12px" }}>
        {displayItems.map((snap) => (
          <div
            key={snap.id}
            style={{
              position: "relative", aspectRatio: "1/1", borderRadius: "6px", overflow: "hidden",
              border: `2px solid ${snap.edgeColor}`,
              background: snap.imgUrl ? `url(${snap.imgUrl}) center/cover no-repeat` : snap.bgImg,
              boxShadow: "0 4px 6px rgba(0,0,0,0.3)",
            }}
          >
            <svg style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", zIndex: 2, pointerEvents: "none" }}>
              <circle cx="50%" cy="50%" r="4" fill="#ffeb3b" />
              <line x1="25%" y1="25%" x2="75%" y2="25%" stroke="#00ffcc" strokeWidth="1.5" strokeDasharray="2,2" />
              <line x1="75%" y1="25%" x2="75%" y2="75%" stroke="#00ffcc" strokeWidth="1.5" strokeDasharray="2,2" />
              <line x1="75%" y1="75%" x2="25%" y2="75%" stroke="#00ffcc" strokeWidth="1.5" strokeDasharray="2,2" />
              <line x1="25%" y1="75%" x2="25%" y2="25%" stroke="#00ffcc" strokeWidth="1.5" strokeDasharray="2,2" />
              <line x1="25%" y1="25%" x2="50%" y2="50%" stroke="#38a169" strokeWidth="1" />
              <line x1="75%" y1="25%" x2="50%" y2="50%" stroke="#38a169" strokeWidth="1" />
              <line x1="75%" y1="75%" x2="50%" y2="50%" stroke="#38a169" strokeWidth="1" />
              <line x1="25%" y1="75%" x2="50%" y2="50%" stroke="#38a169" strokeWidth="1" />
              <circle cx="25%" cy="25%" r="3" fill="#e53e3e" />
              <circle cx="75%" cy="25%" r="3" fill="#e53e3e" />
              <circle cx="75%" cy="75%" r="3" fill="#e53e3e" />
              <circle cx="25%" cy="75%" r="3" fill="#e53e3e" />
            </svg>
            <div style={{ position: "absolute", bottom: 0, left: 0, right: 0, background: "rgba(15,23,42,0.85)", padding: "6px", zIndex: 3, borderTop: "1px solid #2d3748" }}>
              <div style={{ fontSize: "11px", fontWeight: "bold", color: "#fff", textOverflow: "ellipsis", overflow: "hidden", whiteSpace: "nowrap" }}>{snap.label}</div>
              <div style={{ display: "flex", justifyContent: "space-between", marginTop: "2px", fontSize: "9px", color: "#a0aec0" }}>
                <span>{snap.tag}</span>
                <span style={{ color: "#4fd1c5", fontFamily: "monospace" }}>{(snap.conf * 100).toFixed(0)}%</span>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Main Page ────────────────────────────────────────────────────────────────
export default function BarcodeVerificationPage() {
  // ── Camera source state ──
  const [cameraSource, setCameraSource] = useState(CAMERA_SOURCES.WEBCAM);
  const [piStreamUrl, setPiStreamUrl]   = useState(DEFAULT_PI_STREAM_URL);

  // ── All three source refs + helpers from useCameraSource ──
  const {
    mediaElRef,
    isMediaReady,
    status: cameraStatus,
    error:  cameraError,
    // Individual element refs (always mounted in DOM)
    webcamVideoRef,
    piImgRef,
    mobileImgRef,
    // Mobile pairing
    sessionId,
    pairingUrl,
  } = useCameraSource({ source: cameraSource, piStreamUrl });

  // ── Business / invoice state (unchanged) ──
  const [currentInvoice] = useState({
    id: "INV-2026-8891",
    client: "Global Logistics Hub",
    itemsCount: 3,
    status: "Pending Verification",
  });
  const [barcodeInput, setBarcodeInput] = useState("");
  const [scannedItems, setScannedItems] = useState([]);
  const [detections, setDetections]     = useState([
    { class_name: "Industrial Gearbox Component", confidence: 0.94, x1: 120, y1: 180, x2: 340, y2: 410 },
    { class_name: "Micro-Switch Pack",            confidence: 0.88, x1: 400, y1: 100, x2: 520, y2: 230 },
  ]);

  // ── Tracking toggles (unchanged) ──
  const [trackingEnabled, setTrackingEnabled] = useState(true);
  const [showFace,   setShowFace]   = useState(true);
  const [showHands,  setShowHands]  = useState(true);
  const [showPose,   setShowPose]   = useState(true);

  // ── Audit-ready state machine (unchanged) ──
  const [isAuditReady, setIsAuditReady]     = useState(false);
  const stabilityTimerRef = useRef(null);

  // ── Live YOLO / mismatch state (unchanged) ──
  const [activeInvoiceItemId]               = useState(1);
  const [mismatchError, setMismatchError]   = useState(null);
  const [liveAuditMetrics, setLiveAuditMetrics] = useState({ detected: 0, expected: 0 });
  const [matrixSnapshots, setMatrixSnapshots]   = useState([
    { id: 1, label: "Industrial Gearbox", conf: 0.94, tag: "Front View",    edgeColor: "#38a169", bgImg: "linear-gradient(135deg, #1a202c, #111827)" },
    { id: 2, label: "Industrial Gearbox", conf: 0.89, tag: "Hand Occluded", edgeColor: "#38a169", bgImg: "linear-gradient(135deg, #2d3748, #1a202c)" },
    { id: 3, label: "Industrial Gearbox", conf: 0.91, tag: "Low Light",     edgeColor: "#3182ce", bgImg: "linear-gradient(135deg, #111827, #030712)" },
    { id: 4, label: "Industrial Gearbox", conf: 0.86, tag: "Rotated 45°",   edgeColor: "#e53e3e", bgImg: "linear-gradient(135deg, #1e1b4b, #2e1065)" },
    { id: 5, label: "Micro-Switch Pack",  conf: 0.99, tag: "Standard View", edgeColor: "#38a169", bgImg: "linear-gradient(135deg, #4a5568, #2d3748)" },
    { id: 6, label: "Micro-Switch Pack",  conf: 0.95, tag: "Operator Grip", edgeColor: "#4fd1c5", bgImg: "linear-gradient(135deg, #0f172a, #1e293b)" },
    { id: 7, label: "Micro-Switch Pack",  conf: 0.88, tag: "Motion Blur",   edgeColor: "#dd6b20", bgImg: "linear-gradient(135deg, #1c1917, #0c0a09)" },
    { id: 8, label: "Micro-Switch Pack",  conf: 0.92, tag: "Partial Crop",  edgeColor: "#3182ce", bgImg: "linear-gradient(135deg, #022c22, #000000)" },
  ]);

  // ── MediaPipe hook (unchanged) ──
  const { trackingData, fps, isReady, loadingStatus } = useMediaPipeTracking(
    mediaElRef,
    trackingEnabled,
    isMediaReady
  );

  // ── Audit-ready state machine (unchanged) ──
  useEffect(() => {
    if (!trackingEnabled || !trackingData) { setIsAuditReady(false); return; }
    const hasFace = trackingData.faceLandmarks && trackingData.faceLandmarks[0]?.length > 0;
    if (hasFace) {
      if (!stabilityTimerRef.current) {
        stabilityTimerRef.current = setTimeout(() => setIsAuditReady(true), 1500);
      }
    } else {
      if (stabilityTimerRef.current) { clearTimeout(stabilityTimerRef.current); stabilityTimerRef.current = null; }
      setIsAuditReady(false);
    }
    return () => { if (stabilityTimerRef.current) clearTimeout(stabilityTimerRef.current); };
  }, [trackingData, trackingEnabled]);

  // ── Backend frame-processing loop (unchanged) ──
  useEffect(() => {
    if (!isMediaReady || !mediaElRef.current) return;
    const intervalId = setInterval(() => {
      if (!trackingEnabled) return;
      const mediaElement = mediaElRef.current;
      const canvas = document.createElement("canvas");
      const nativeW = mediaElement.videoWidth  || mediaElement.naturalWidth  || 640;
      const nativeH = mediaElement.videoHeight || mediaElement.naturalHeight || 480;
      canvas.width  = nativeW;
      canvas.height = nativeH;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.drawImage(mediaElement, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((blob) => {
        if (!blob) return;
        const formData = new FormData();
        formData.append("file", blob, "operator-live-frame.jpg");
        const token = localStorage.getItem("token");
        fetch(`http://localhost:8000/api/detection/process-frame/${activeInvoiceItemId}`, {
          method: "POST",
          headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}) },
          body: formData,
        })
          .then((res) => { if (!res.ok) throw new Error(`HTTP ${res.status}`); return res.json(); })
          .then((data) => {
            if (data.status === "match") {
              setMismatchError(null);
              if (data.detections && Array.isArray(data.detections)) {
                setDetections(data.detections);
                data.detections.forEach((det, idx) => {
                  const x = Math.max(0, det.x1 ?? 0);
                  const y = Math.max(0, det.y1 ?? 0);
                  const w = (det.x2 ?? 0) - x;
                  const h = (det.y2 ?? 0) - y;
                  if (w > 10 && h > 10 && x + w <= nativeW && y + h <= nativeH) {
                    const cropCanvas = document.createElement("canvas");
                    cropCanvas.width  = w;
                    cropCanvas.height = h;
                    const cropCtx = cropCanvas.getContext("2d");
                    if (cropCtx) {
                      cropCtx.drawImage(mediaElement, x, y, w, h, 0, 0, w, h);
                      const base64Crop = cropCanvas.toDataURL("image/jpeg", 0.9);
                      setMatrixSnapshots((prev) => [{
                        id: `live-${Date.now()}-${idx}`,
                        label: det.class_name ?? "Verified Unit",
                        conf:  det.confidence ?? 1.0,
                        tag:   `Live (${data.detected_qty}/${data.expected_qty})`,
                        edgeColor: "#4fd1c5",
                        imgUrl: base64Crop,
                      }, ...prev].slice(0, 8));
                    }
                  }
                });
              }
              setLiveAuditMetrics({ detected: data.detected_qty, expected: data.expected_qty });
            } else if (data.status === "mismatch") {
              setMismatchError({ expected: data.invoice_product, found: data.detected_product, score: data.similarity_score });
              setDetections([]);
            }
          })
          .catch(() => {});
      }, "image/jpeg", 0.85);
    }, 500);
    return () => clearInterval(intervalId);
  }, [isMediaReady, cameraSource, trackingEnabled, activeInvoiceItemId]);

  // ── Normalised detections (unchanged) ──
  const { width: liveW, height: liveH } = getElementDimensions(mediaElRef.current);
  const VW = liveW || 640;
  const VH = liveH || 480;
  const normalisedDetections = useMemo(() => {
    return (detections ?? []).map((d) => ({
      label:      d.class_name ?? d.label ?? d.name ?? "Product",
      confidence: d.confidence ?? d.score ?? 1,
      bbox: [
        (d.x1 ?? 0) / VW,
        (d.y1 ?? 0) / VH,
        ((d.x2 ?? 0) - (d.x1 ?? 0)) / VW,
        ((d.y2 ?? 0) - (d.y1 ?? 0)) / VH,
      ],
    }));
  }, [detections, VW, VH]);

  // ── Handlers (unchanged) ──
  const handleBarcodeSubmit = (e) => {
    e.preventDefault();
    if (!barcodeInput.trim()) return;
    if (trackingEnabled && !isAuditReady) {
      alert("Audit Blocked: Ensure operator is fully aligned and stable in camera viewport bounds before manual scanning.");
      return;
    }
    setScannedItems((prev) => [...prev, { code: barcodeInput, timestamp: new Date().toLocaleTimeString() }]);
    setBarcodeInput("");
  };

  const simulateSwapProduct = () => {
    setDetections([{ class_name: "Heavy-Duty Battery Terminal", confidence: 0.91, x1: 200, y1: 150, x2: 450, y2: 390 }]);
  };

  // ── Visibility helper — only the active source is visible ──────────────
  const showStyle  = { width: "100%", height: "100%", objectFit: "cover", display: "block" };
  const hiddenStyle = { ...showStyle, display: "none" };

  // ── Render ───────────────────────────────────────────────────────────────
  return (
    <div style={{ padding: "20px", fontFamily: "sans-serif", background: "#0f1319", color: "#e2e8f0", minHeight: "100vh" }}>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "20px", borderBottom: "1px solid #2d3748", paddingBottom: "15px" }}>
        <div>
          <h1 style={{ margin: 0, fontSize: "22px", color: "#fff" }}>Smart Inventory Verification Pipeline</h1>
          <p style={{ margin: "4px 0 0 0", color: "#a0aec0", fontSize: "13px" }}>Warehouse Audit Automation Terminal</p>
        </div>
        <div style={{ background: "#1a202c", padding: "10px 15px", borderRadius: "6px", border: "1px solid #2d3748", textAlign: "right" }}>
          <div style={{ fontSize: "12px", color: "#718096" }}>INVOICE CONTEXT CODE</div>
          <div style={{ fontSize: "15px", fontWeight: "bold", color: "#4fd1c5" }}>{currentInvoice.id}</div>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: "20px" }}>
        {/* LEFT COLUMN */}
        <div style={{ display: "flex", flexDirection: "column", gap: "15px" }}>
          {/* Mismatch banner */}
          {mismatchError && (
            <div style={{ background: "#742a2a", border: "1px solid #f56565", color: "#fff", padding: "12px 16px", borderRadius: "6px", fontSize: "14px", display: "flex", flexDirection: "column", gap: "4px" }}>
              <strong style={{ color: "#fc8181" }}>⚠️ CRITICAL AUDIT MISMATCH DETECTED</strong>
              <div>Pipeline expected <b>{mismatchError.expected}</b> but camera detected <b>{mismatchError.found}</b>!</div>
              <div style={{ fontSize: "11px", color: "#feb2b2", fontFamily: "monospace" }}>Confidence Similarity Index: {(mismatchError.score * 100).toFixed(1)}%</div>
            </div>
          )}

          {/* ── VIDEO CONTAINER ─────────────────────────────────── */}
          <div
            className="video-container"
            style={{ position: "relative", borderRadius: "8px", overflow: "hidden", background: "#000", boxShadow: "0 10px 25px -5px rgba(0,0,0,0.7)", aspectRatio: "16/9", width: "100%" }}
          >
            {/*
             * KEY CHANGE: All three source elements are always mounted in the
             * DOM so their refs are always valid.  Only the active source is
             * visible via display: block/none.  This prevents the MediaPipe
             * hook from receiving a null ref when the source changes.
             */}

            {/* Webcam — visible when source === WEBCAM */}
            <video
              ref={webcamVideoRef}
              autoPlay
              playsInline
              muted
              style={cameraSource === CAMERA_SOURCES.WEBCAM ? showStyle : hiddenStyle}
            />

            {/* Pi MJPEG — visible when source === PI */}
            <img
              ref={piImgRef}
              alt="Raspberry Pi camera feed"
              style={cameraSource === CAMERA_SOURCES.PI ? showStyle : hiddenStyle}
            />

            {/* Mobile MJPEG (HTTP push → backend buffer → re-stream) — visible when source === MOBILE */}
            <img
              ref={mobileImgRef}
              alt="Mobile camera feed"
              style={cameraSource === CAMERA_SOURCES.MOBILE ? showStyle : hiddenStyle}
            />

            {/* Mobile pairing overlay (QR code) */}
            {cameraSource === CAMERA_SOURCES.MOBILE && (
              <MobilePairingPanel
                pairingUrl={pairingUrl}
                sessionId={sessionId}
                status={cameraStatus}
                isReady={isMediaReady}
              />
            )}

            {/* Generic camera error overlay */}
            {cameraError && cameraSource !== CAMERA_SOURCES.MOBILE && (
              <div style={{ position: "absolute", top: 0, left: 0, right: 0, bottom: 0, zIndex: 25, background: "rgba(15,19,25,0.92)", color: "#fc8181", display: "flex", justifyContent: "center", alignItems: "center", textAlign: "center", padding: "20px", fontSize: "13px" }}>
                {cameraError}
              </div>
            )}

            {/* Audit status HUD */}
            {trackingEnabled && (
              <div style={{ position: "absolute", top: "15px", right: "15px", zIndex: 20, padding: "6px 12px", borderRadius: "4px", fontSize: "11px", fontWeight: "bold", fontFamily: "monospace", background: isAuditReady ? "rgba(0,200,0,0.85)" : "rgba(230,150,0,0.85)", color: "#fff", letterSpacing: "1px" }}>
                {isAuditReady ? "AUDIT STABLE • SECURE COUNTING ACTIVE" : "LOCKING INITIAL OPERATOR COORD..."}
              </div>
            )}

            {/* MediaPipe overlay canvas */}
            <TrackingOverlayCanvas
              trackingData={trackingData}
              fps={fps}
              yoloDetections={normalisedDetections}
              sourceRef={mediaElRef}
              enabled={trackingEnabled}
              showFace={showFace}
              showHands={showHands}
              showPose={showPose}
              isAuditReady={isAuditReady}
            />

            {/* Control panel HUD */}
            <TrackingControlPanel
              trackingEnabled={trackingEnabled}
              setTrackingEnabled={setTrackingEnabled}
              showFace={showFace}      setShowFace={setShowFace}
              showHands={showHands}    setShowHands={setShowHands}
              showPose={showPose}      setShowPose={setShowPose}
              fps={fps}
              isReady={isReady}
              loadingStatus={loadingStatus}
              cameraSource={cameraSource}
              setCameraSource={setCameraSource}
              piStreamUrl={piStreamUrl}
              setPiStreamUrl={setPiStreamUrl}
              cameraStatus={cameraStatus}
              cameraError={cameraError}
              // NEW mobile props
              mobilePairingUrl={pairingUrl}
              mobileSessionId={sessionId}
              mobileIsReady={isMediaReady && cameraSource === CAMERA_SOURCES.MOBILE}
            />
          </div>

          {/* Simulate button */}
          <div style={{ background: "#1a202c", padding: "15px", borderRadius: "6px", border: "1px solid #2d3748", display: "flex", gap: "10px" }}>
            <button
              onClick={simulateSwapProduct}
              style={{ background: "#3182ce", color: "#fff", border: "none", padding: "8px 14px", borderRadius: "4px", cursor: "pointer", fontSize: "13px", fontWeight: "500" }}
            >
              Simulate Live Inventory Swap (YOLO Frame)
            </button>
            <div style={{ display: "flex", alignItems: "center", fontSize: "12px", color: "#a0aec0" }}>
              ℹ️ Bounding box updates feed asynchronously from your backend pipeline worker.
            </div>
          </div>

          <ProductAuditMatrix snapshotHistory={matrixSnapshots} />
        </div>

        {/* RIGHT COLUMN (unchanged) */}
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
          {/* Live audit counters */}
          <div style={{ background: "#1a202c", padding: "15px 20px", borderRadius: "6px", border: "1px solid #2d3748", display: "flex", justifyContent: "space-around", alignItems: "center" }}>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "11px", color: "#a0aec0", marginBottom: "4px" }}>EXPECTED UNITS</div>
              <div style={{ fontSize: "24px", fontWeight: "bold", color: "#fff" }}>{liveAuditMetrics.expected}</div>
            </div>
            <div style={{ width: "1px", height: "30px", background: "#2d3748" }} />
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "11px", color: "#a0aec0", marginBottom: "4px" }}>VERIFIED UNITS</div>
              <div style={{ fontSize: "24px", fontWeight: "bold", color: "#4fd1c5" }}>{liveAuditMetrics.detected}</div>
            </div>
          </div>

          {/* Barcode scanner */}
          <div style={{ background: "#1a202c", padding: "20px", borderRadius: "6px", border: "1px solid #2d3748" }}>
            <h3 style={{ marginTop: 0, marginBottom: "15px", fontSize: "16px", color: "#fff", borderBottom: "1px solid #2d3748", paddingBottom: "8px" }}>
              Barcode Entry Scanner
            </h3>
            <form onSubmit={handleBarcodeSubmit} style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
              <label style={{ fontSize: "12px", color: "#a0aec0" }}>Scan Product Code Label</label>
              <input
                type="text"
                value={barcodeInput}
                onChange={(e) => setBarcodeInput(e.target.value)}
                placeholder="Ex: 7421000983"
                style={{ background: "#2d3748", border: "1px solid #4a5568", padding: "10px", borderRadius: "4px", color: "#fff", fontSize: "14px" }}
              />
              <button
                type="submit"
                style={{ background: "#38a169", color: "#fff", border: "none", padding: "10px", borderRadius: "4px", cursor: "pointer", fontWeight: "bold", marginTop: "4px" }}
              >
                Log Scanned Unit
              </button>
            </form>
          </div>

          {/* Audit log */}
          <div style={{ background: "#1a202c", padding: "20px", borderRadius: "6px", border: "1px solid #2d3748", flexGrow: 1 }}>
            <h3 style={{ marginTop: 0, marginBottom: "12px", fontSize: "16px", color: "#fff" }}>
              Active Session Audit Log ({scannedItems.length})
            </h3>
            {scannedItems.length === 0 ? (
              <div style={{ color: "#718096", fontSize: "13px", textAlign: "center", padding: "30px 0" }}>
                No serial items parsed during this verification cycle.
              </div>
            ) : (
              <div style={{ maxHeight: "250px", overflowY: "auto", display: "flex", flexDirection: "column", gap: "8px" }}>
                {scannedItems.map((item, index) => (
                  <div key={index} style={{ background: "#2d3748", padding: "8px 12px", borderRadius: "4px", display: "flex", justifyContent: "space-between", fontSize: "13px" }}>
                    <span style={{ fontFamily: "monospace", color: "#e2e8f0" }}>{item.code}</span>
                    <span style={{ color: "#718096", fontSize: "11px" }}>{item.timestamp}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
