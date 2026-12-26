/**
 * components/tracking/MobilePairingPanel.jsx
 *
 * Shown inside the video container when source === MOBILE and the stream is
 * not yet live.  Renders a QR code (via the qrcode.react library) so the
 * operator can quickly scan and open the pairing URL on their phone.
 *
 * Install dependency once:
 *   npm install qrcode.react
 */

import React from "react";
import { QRCodeSVG } from "qrcode.react";

export default function MobilePairingPanel({ pairingUrl, sessionId, status, isReady }) {
  if (isReady) return null;   // Stream is live — no panel needed

  return (
    <div style={{
      position: "absolute",
      inset: 0,
      zIndex: 30,
      background: "rgba(10, 14, 20, 0.95)",
      display: "flex",
      flexDirection: "column",
      alignItems: "center",
      justifyContent: "center",
      gap: "20px",
      padding: "30px",
      textAlign: "center",
      fontFamily: "monospace",
    }}>
      {/* Icon */}
      <div style={{ fontSize: "42px" }}>📱</div>

      {/* Title */}
      <div style={{ color: "#fff", fontSize: "16px", fontWeight: "bold", letterSpacing: "1px" }}>
        MOBILE CAMERA PAIRING
      </div>

      {/* QR Code */}
      <div style={{
        padding: "12px",
        background: "#fff",
        borderRadius: "8px",
        boxShadow: "0 4px 20px rgba(0,229,255,0.2)",
      }}>
        <QRCodeSVG
          value={pairingUrl}
          size={160}
          level="H"
          includeMargin={false}
        />
      </div>

      {/* URL */}
      <div style={{ fontSize: "10px", color: "#718096", maxWidth: "260px", wordBreak: "break-all" }}>
        {pairingUrl}
      </div>

      {/* Session ID */}
      <div style={{ fontSize: "11px", color: "#4fd1c5", letterSpacing: "2px" }}>
        SESSION: {sessionId}
      </div>

      {/* Status */}
      <div style={{
        fontSize: "12px",
        color: "#a0aec0",
        display: "flex",
        alignItems: "center",
        gap: "8px",
      }}>
        {/* Pulse dot */}
        <span style={{
          width: "8px",
          height: "8px",
          borderRadius: "50%",
          background: "#f6ad55",
          display: "inline-block",
          animation: "pulse 1.4s ease-in-out infinite",
        }} />
        {status}
      </div>

      {/* Instructions */}
      <div style={{
        fontSize: "11px",
        color: "#4a5568",
        maxWidth: "260px",
        lineHeight: "1.6",
      }}>
        Open your phone camera, scan the QR code, then tap <b style={{ color: "#a0aec0" }}>Allow</b> when
        the browser asks for camera access.  Keep this tab open.
      </div>

      <style>{`
        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50%       { opacity: 0.3; }
        }
      `}</style>
    </div>
  );
}
