/**
 * components/tracking/TrackingControlPanel.jsx  (UPDATED)
 *
 * Changes vs original:
 *   • Imports CAMERA_SOURCES.MOBILE
 *   • Adds a third "📱 Mobile" button in the camera source row
 *   • Shows a compact mobile-pairing status strip when MOBILE is selected
 *   • All existing props and layout preserved exactly
 */

import React from "react";
import { CAMERA_SOURCES } from "../../hooks/useCameraSource";

export default function TrackingControlPanel({
  trackingEnabled,
  setTrackingEnabled,
  showFace,
  setShowFace,
  showHands,
  setShowHands,
  showPose,
  setShowPose,
  fps,
  isReady,
  loadingStatus,
  // Camera source controls
  cameraSource,
  setCameraSource,
  piStreamUrl,
  setPiStreamUrl,
  cameraStatus,
  cameraError,
  // Mobile-specific (new)
  mobilePairingUrl,
  mobileSessionId,
  mobileIsReady,
}) {
  const activeBtn = (src) => ({
    border:     cameraSource === src ? "1px solid #00E5FF" : "1px solid #3f485c",
    background: cameraSource === src ? "rgba(0,229,255,0.15)"  : "transparent",
    color:      cameraSource === src ? "#00E5FF" : "#aaa",
  });

  return (
    <div style={{
      position:   "absolute",
      bottom:     "15px",
      left:       "15px",
      zIndex:     20,
      background: "rgba(20, 24, 33, 0.92)",
      border:     "1px solid #3f485c",
      borderRadius: "6px",
      padding:    "12px",
      color:      "#fff",
      fontFamily: "monospace",
      fontSize:   "12px",
      boxShadow:  "0 4px 12px rgba(0,0,0,0.5)",
      width:      "300px",
    }}>
      {/* Header row */}
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "8px", borderBottom: "1px solid #3f485c", paddingBottom: "4px" }}>
        <span style={{ fontWeight: "bold", color: "#00E5FF" }}>AI AUDIT ENGINE</span>
        <span style={{ color: "#00FF88" }}>{trackingEnabled ? `FPS: ${fps}` : "OFF"}</span>
      </div>

      {/* ── CAMERA SOURCE SELECTOR ────────────────────────── */}
      <div style={{ marginBottom: "10px", paddingBottom: "8px", borderBottom: "1px solid #3f485c" }}>
        <div style={{ color: "#718096", marginBottom: "6px", letterSpacing: "0.5px" }}>CAMERA SOURCE</div>

        {/* Three-button row */}
        <div style={{ display: "flex", gap: "4px", marginBottom: "6px" }}>
          <button
            type="button"
            onClick={() => setCameraSource(CAMERA_SOURCES.WEBCAM)}
            style={{
              flex: 1, padding: "6px 3px", fontSize: "10px", fontFamily: "monospace",
              borderRadius: "4px", cursor: "pointer", ...activeBtn(CAMERA_SOURCES.WEBCAM),
            }}
          >
            💻 Webcam
          </button>
          <button
            type="button"
            onClick={() => setCameraSource(CAMERA_SOURCES.PI)}
            style={{
              flex: 1, padding: "6px 3px", fontSize: "10px", fontFamily: "monospace",
              borderRadius: "4px", cursor: "pointer", ...activeBtn(CAMERA_SOURCES.PI),
            }}
          >
            📷 Pi Cam
          </button>
          {/* ── NEW: Mobile button ── */}
          <button
            type="button"
            onClick={() => setCameraSource(CAMERA_SOURCES.MOBILE)}
            style={{
              flex: 1, padding: "6px 3px", fontSize: "10px", fontFamily: "monospace",
              borderRadius: "4px", cursor: "pointer", ...activeBtn(CAMERA_SOURCES.MOBILE),
            }}
          >
            📱 Mobile
          </button>
        </div>

        {/* Pi URL input */}
        {cameraSource === CAMERA_SOURCES.PI && (
          <input
            type="text"
            value={piStreamUrl}
            onChange={(e) => setPiStreamUrl(e.target.value)}
            placeholder="http://raspberrypi.local:5000/video_feed"
            style={{
              width: "100%", boxSizing: "border-box", background: "#2d3748",
              border: "1px solid #4a5568", borderRadius: "4px", padding: "6px",
              color: "#fff", fontSize: "11px", fontFamily: "monospace", marginBottom: "6px",
            }}
          />
        )}

        {/* Mobile pairing status strip */}
        {cameraSource === CAMERA_SOURCES.MOBILE && (
          <div style={{
            background: "#0d1117", border: "1px solid #2d3748", borderRadius: "4px",
            padding: "6px 8px", marginBottom: "6px", fontSize: "10px",
          }}>
            <div style={{ color: "#718096", marginBottom: "3px" }}>SESSION</div>
            <div style={{ color: "#4fd1c5", letterSpacing: "1px", marginBottom: "4px", wordBreak: "break-all" }}>
              {mobileSessionId || "—"}
            </div>
            <div style={{
              display: "flex", alignItems: "center", gap: "5px",
              color: mobileIsReady ? "#68d391" : "#f6ad55",
            }}>
              <span style={{
                width: "6px", height: "6px", borderRadius: "50%", display: "inline-block",
                background: mobileIsReady ? "#68d391" : "#f6ad55",
              }} />
              {mobileIsReady ? "Mobile stream live" : "Awaiting mobile — scan QR in viewport"}
            </div>
          </div>
        )}

        {/* Status / error line */}
        <div style={{ color: cameraError ? "#fc8181" : "#a0aec0", fontSize: "11px" }}>
          {cameraError ? `⚠ ${cameraError}` : cameraStatus}
        </div>
      </div>

      {/* Status */}
      <div style={{ marginBottom: "8px" }}>
        <span>Status: {loadingStatus}</span>
      </div>

      {/* Pipeline toggle */}
      <div style={{ display: "flex", alignItems: "center", marginBottom: "10px" }}>
        <label style={{ display: "flex", alignItems: "center", cursor: "pointer", width: "100%" }}>
          <input
            type="checkbox"
            checked={trackingEnabled}
            onChange={(e) => setTrackingEnabled(e.target.checked)}
            style={{ marginRight: "8px" }}
          />
          <span style={{ color: trackingEnabled ? "#00FF88" : "#aaa" }}>
            {trackingEnabled ? "Disable Pipeline Tracking" : "Enable Pipeline Tracking"}
          </span>
        </label>
      </div>

      {/* Sub-toggles */}
      {trackingEnabled && isReady && (
        <div style={{ display: "flex", flexDirection: "column", gap: "6px", paddingLeft: "4px", borderLeft: "2px solid #3f485c" }}>
          <label style={{ display: "flex", alignItems: "center", cursor: "pointer" }}>
            <input type="checkbox" checked={showFace} onChange={(e) => setShowFace(e.target.checked)} style={{ marginRight: "6px" }} />
            Face Mesh & Box
          </label>
          <label style={{ display: "flex", alignItems: "center", cursor: "pointer" }}>
            <input type="checkbox" checked={showHands} onChange={(e) => setShowHands(e.target.checked)} style={{ marginRight: "6px" }} />
            Hand Skeleton
          </label>
          <label style={{ display: "flex", alignItems: "center", cursor: "pointer" }}>
            <input type="checkbox" checked={showPose} onChange={(e) => setShowPose(e.target.checked)} style={{ marginRight: "6px" }} />
            Upper Body Skeleton
          </label>
        </div>
      )}
    </div>
  );
}
