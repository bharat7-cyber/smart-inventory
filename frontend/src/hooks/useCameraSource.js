/**
 * hooks/useCameraSource.js
 *
 * Unified camera-source abstraction.  Supports three sources:
 *   WEBCAM  — browser getUserMedia (<video>)
 *   PI      — Raspberry Pi MJPEG stream (<img>)
 *   MOBILE  — Phone camera frames pushed over HTTP to the backend's
 *             mobile-buffer, re-streamed as MJPEG (<img>) — architecturally
 *             identical to PI. No WebRTC, no getUserMedia on this page.
 *
 * Mobile capture flow:
 *   1. VerificationPage shows a QR code pointing to GET /mobile-cam on the
 *      FastAPI backend (served directly by detection.py, NOT a React route).
 *   2. The phone scans it, opens its rear camera via getUserMedia, and POSTs
 *      JPEG frames to POST /api/detection/mobile-push at ~15 fps.
 *   3. This hook simply consumes the resulting MJPEG re-stream from
 *      GET /api/detection/video-feed?camera_type=mobile_buffer — identical
 *      to how PI works.  No browser camera API is used here.
 *
 * The hook returns a single `mediaElRef` that always points to the live
 * element currently providing frames, regardless of source.  All downstream
 * consumers (TrackingOverlayCanvas, BarcodeVerificationPage frame-loop, etc.)
 * rely only on this ref and the { isMediaReady, status, error } booleans —
 * so no changes are required there.
 */

import { useRef, useState, useEffect, useMemo } from "react";
import { detectionAPI } from "../services/api";

// ── Source constants ─────────────────────────────────────────────────────────
export const CAMERA_SOURCES = {
  WEBCAM: "webcam",
  PI: "pi",
  MOBILE: "mobile",
};

export const DEFAULT_PI_STREAM_URL = "http://raspberrypi.local:5000/video_feed";

// ── Dimension helper (unchanged) ─────────────────────────────────────────────
export function getElementDimensions(el) {
  if (!el) return { width: 0, height: 0 };
  if (el.tagName === "VIDEO") {
    return { width: el.videoWidth || el.clientWidth, height: el.videoHeight || el.clientHeight };
  }
  if (el.tagName === "IMG") {
    return { width: el.naturalWidth || el.clientWidth, height: el.naturalHeight || el.clientHeight };
  }
  return { width: el.clientWidth, height: el.clientHeight };
}

// ── Main hook ────────────────────────────────────────────────────────────────
export function useCameraSource({ source, piStreamUrl }) {
  // ── Webcam refs & state ──
  const webcamVideoRef = useRef(null);
  const [webcamReady, setWebcamReady] = useState(false);
  const [webcamError, setWebcamError] = useState(null);
  const streamRef = useRef(null);

  // ── Pi refs & state ──
  const piImgRef = useRef(null);
  const [piReady, setPiReady] = useState(false);
  const [piError, setPiError] = useState(null);

  // ── Mobile (HTTP push → MJPEG buffer, same pipeline as Pi) ──
  const mobileImgRef = useRef(null);
  const [mobileReady, setMobileReady] = useState(false);
  const [mobileError, setMobileError] = useState(null);

  // Stable per-mount session id used only for the QR pairing URL / display.
  // No signalling role — the phone page POSTs frames independently and the
  // backend buffer doesn't require a session to function.
  const sessionId = useMemo(
    () => `mobile_${Math.random().toString(36).slice(2, 10)}`,
    []
  );

  // pairingUrl points to GET /mobile-cam on the FastAPI backend (NOT a React
  // route).  The window.location.origin is used so the URL works across
  // dev proxies (Vite → :8000) and production deployments alike.
  const pairingUrl = useMemo(() => {
  return `http://127.0.0.1:8000/mobile-cam?session=${sessionId}`;
}, [sessionId]);

  const mobileStatus = mobileError
    ? "Mobile stream error"
    : mobileReady
    ? "Mobile stream active"
    : "Waiting for phone to start pushing frames…";

  // ── Webcam lifecycle ──────────────────────────────────────────
  useEffect(() => {
    if (source !== CAMERA_SOURCES.WEBCAM) {
      // Stop webcam when not in use to free the hardware lock
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
      setWebcamReady(false);
      setWebcamError(null);
      return;
    }

    let cancelled = false;
    setWebcamError(null);

    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment" }, audio: false })
      .then((stream) => {
        if (cancelled) { stream.getTracks().forEach((t) => t.stop()); return; }
        streamRef.current = stream;
        if (webcamVideoRef.current) {
          webcamVideoRef.current.srcObject = stream;
          webcamVideoRef.current.onloadedmetadata = () => {
            if (!cancelled) setWebcamReady(true);
          };
        }
      })
      .catch((err) => {
        if (!cancelled) setWebcamError(err.message || "Camera access denied");
      });

    return () => {
      cancelled = true;
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
      setWebcamReady(false);
    };
  }, [source]);

  // ── Pi MJPEG lifecycle ────────────────────────────────────────
  useEffect(() => {
    if (source !== CAMERA_SOURCES.PI) {
      setPiReady(false);
      setPiError(null);
      return;
    }

    if (!piImgRef.current) return;

    const img = piImgRef.current;
    setPiError(null);
    setPiReady(false);

    const onLoad = () => setPiReady(true);
    const onError = () => {
      setPiError("Cannot reach Pi stream — check URL and network.");
      setPiReady(false);
    };

    img.addEventListener("load", onLoad);
    img.addEventListener("error", onError);
    img.src = piStreamUrl;

    return () => {
      img.removeEventListener("load", onLoad);
      img.removeEventListener("error", onError);
      img.src = "";
      setPiReady(false);
    };
  }, [source, piStreamUrl]);

  // ── Mobile MJPEG lifecycle (identical shape to Pi) ─────────────
  // Points at the same /detection/video-feed endpoint with
  // camera_type=mobile_buffer. The backend reads whatever frame the phone most
  // recently POSTed to /api/detection/mobile-push and re-streams it here.
  // No browser camera API and no peer connection are involved in this hook.
  useEffect(() => {
    if (source !== CAMERA_SOURCES.MOBILE) {
      setMobileReady(false);
      setMobileError(null);
      return;
    }

    if (!mobileImgRef.current) return;

    const img = mobileImgRef.current;
    setMobileError(null);
    setMobileReady(false);

    const onLoad = () => setMobileReady(true);
    const onError = () => {
      setMobileError("Cannot reach mobile buffer stream — ensure the phone is pushing frames.");
      setMobileReady(false);
    };

    img.addEventListener("load", onLoad);
    img.addEventListener("error", onError);
    img.src = `${detectionAPI.getVideoFeedUrl("mobile_buffer")}&ts=${Date.now()}`;

    return () => {
      img.removeEventListener("load", onLoad);
      img.removeEventListener("error", onError);
      img.src = "";
      setMobileReady(false);
    };
  }, [source]);

  // ── Unified exports ───────────────────────────────────────────
  let mediaElRef, isMediaReady, status, error;

  if (source === CAMERA_SOURCES.WEBCAM) {
    mediaElRef    = webcamVideoRef;
    isMediaReady  = webcamReady;
    error         = webcamError;
    status        = webcamError
      ? "Webcam error"
      : webcamReady
      ? "Webcam active"
      : "Initialising webcam…";
  } else if (source === CAMERA_SOURCES.PI) {
    mediaElRef    = piImgRef;
    isMediaReady  = piReady;
    error         = piError;
    status        = piError
      ? "Pi stream error"
      : piReady
      ? "Pi stream active"
      : "Connecting to Pi stream…";
  } else {
    // MOBILE — same shape as PI: an <img> consuming an MJPEG endpoint.
    // The phone capture page is served by FastAPI at GET /mobile-cam.
    mediaElRef    = mobileImgRef;
    isMediaReady  = mobileReady;
    error         = mobileError;
    status        = mobileStatus;
  }

  return {
    mediaElRef,
    isMediaReady,
    status,
    error,
    // Individual element refs always mounted in the DOM
    webcamVideoRef,
    piImgRef,
    mobileImgRef,
    // Mobile pairing info for the QR panel (display-only, no signalling)
    sessionId,
    pairingUrl,
  };
}
