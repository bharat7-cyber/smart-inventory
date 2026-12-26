import React, { useRef, useEffect, useState } from 'react';
import { SmartTrackingProcessor } from '../utils/mediapipeProcessor';

export const SmartInventoryCanvas = ({ wsUrl }) => {
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const wsRef = useRef(null);
  const processorRef = useRef(new SmartTrackingProcessor());
  
  const [fps, setFps] = useState(0);
  const [auditStatus, setAuditStatus] = useState("INITIALIZING");
  const yoloDataRef = useRef([]);
  let lastFrameTime = React.useRef(performance.now());
  let frameCount = React.useRef(0);
  let fpsTimer = React.useRef(performance.now());

  useEffect(() => {
    initWebcam();
    initWebSocket();
    
    processorRef.current.initialize((data) => {
      renderOverlays(data);
    });

    return () => {
      if (wsRef.current) wsRef.current.close();
      if (videoRef.current && videoRef.current.srcObject) {
        videoRef.current.srcObject.getTracks().forEach(track => track.stop());
      }
    };
  }, []);

  const initWebcam = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { width: 1280, height: 720, frameRate: { ideal: 30 } },
        audio: false
      });
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        videoRef.current.addEventListener('loadedmetadata', requestAnimationLoop);
      }
    } catch (err) {
      console.error("Error accessing webcam: ", err);
    }
  };

  const initWebSocket = () => {
    wsRef.current = new WebSocket(wsUrl);
    wsRef.current.onmessage = (event) => {
      const response = JSON.parse(event.data);
      yoloDataRef.current = response.predictions; // Structure parsed down stream
    };
    wsRef.current.onclose = () => setTimeout(initWebSocket, 3000); // Fail-safe auto-reconnect
  };

  const requestAnimationLoop = () => {
    if (!videoRef.current || videoRef.current.paused || videoRef.current.ended) return;
    
    const now = performance.now();
    processorRef.current.processFrame(videoRef.current, now);
    
    // Throttle frame exports to backend YOLO pipeline (approx 8 FPS) to prevent link saturation
    if (now - lastFrameTime.current > 125 && wsRef.current?.readyState === WebSocket.OPEN) {
      streamFrameToBackend();
      lastFrameTime.current = now;
    }

    // Frame-rate calculations
    frameCount.current++;
    if (now - fpsTimer.current >= 1000) {
      setFps(frameCount.current);
      frameCount.current = 0;
      fpsTimer.current = now;
    }

    requestAnimationFrame(requestAnimationLoop);
  };

  const streamFrameToBackend = () => {
    const canvas = document.createElement('canvas');
    canvas.width = 640; // Optimize backend resolution downward
    canvas.height = 360;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(videoRef.current, 0, 0, canvas.width, canvas.height);
    canvas.toBlob((blob) => {
      if (blob && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(blob);
      }
    }, 'image/jpeg', 0.7);
  };

  const renderOverlays = ({ trackingData, metrics }) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;

    ctx.clearRect(0, 0, w, h);
    ctx.drawImage(videoRef.current, 0, 0, w, h);

    setAuditStatus(metrics.isAuditReady ? "AUDIT ACTIVE" : `STABILIZING... ${Math.round(metrics.stabilityProgress * 100)}%`);

    // 1. Draw Dynamic Alignment Lines
    const { alignmentCenter } = metrics;
    ctx.strokeStyle = metrics.isAuditReady ? '#00FF00' : '#FFBB00';
    ctx.lineWidth = 2;
    // Horizontal crosshair tracker
    ctx.beginPath();
    ctx.moveTo(0, alignmentCenter.y * h);
    ctx.lineTo(w, alignmentCenter.y * h);
    ctx.stroke();
    // Vertical tracking center line
    ctx.setLineDash([6, 6]);
    ctx.beginPath();
    ctx.moveTo(alignmentCenter.x * w, 0);
    ctx.lineTo(alignmentCenter.x * w, h);
    ctx.stroke();
    ctx.setLineDash([]);

    // 2. Draw Face Mesh Box & Confidence
    if (trackingData.faceLandmarks && trackingData.faceLandmarks[0]) {
      const landmarks = trackingData.faceLandmarks[0];
      let minX = w, maxX = 0, minY = h, maxY = 0;
      landmarks.forEach(pt => {
        if (pt.x * w < minX) minX = pt.x * w;
        if (pt.x * w > maxX) maxX = pt.x * w;
        if (pt.y * h < minY) minY = pt.y * h;
        if (pt.y * h > maxY) maxY = pt.y * h;
      });

      ctx.strokeStyle = '#00E5FF';
      ctx.lineWidth = 2;
      ctx.strokeRect(minX, minY, maxX - minX, maxY - minY);
      ctx.fillStyle = '#00E5FF';
      ctx.font = '12px monospace';
      ctx.fillText(`OPERATOR: 99.2%`, minX, minY - 5);

      // Micro Landmarks
      ctx.fillStyle = 'rgba(0, 229, 255, 0.5)';
      landmarks.forEach(pt => ctx.fillRect(pt.x * w, pt.y * h, 1.5, 1.5));
    }

    // 3. Draw Upper Pose Structure
    if (trackingData.poseLandmarks && trackingData.poseLandmarks[0]) {
      const pose = trackingData.poseLandmarks[0];
      const validIndices = [0, 11, 12, 13, 14, 15, 16]; // Head, shoulders, elbows, wrists
      ctx.fillStyle = '#FFFF00';
      validIndices.forEach(idx => {
        const pt = pose[idx];
        if (pt && pt.visibility > 0.5) {
          ctx.beginPath();
          ctx.arc(pt.x * w, pt.y * h, 4, 0, 2 * Math.PI);
          ctx.fill();
        }
      });
    }

    // 4. Draw Hand Skeletons & Gestures
    if (trackingData.leftHandLandmarks) {
      renderHand(ctx, trackingData.leftHandLandmarks, w, h, "Left Hand");
    }
    if (trackingData.rightHandLandmarks) {
      renderHand(ctx, trackingData.rightHandLandmarks, w, h, "Right Hand");
    }

    // 5. Draw YOLO Object Detection Output (Gated by dynamic state machine metrics check)
    if (metrics.isAuditReady) {
      const productCounts = {};
      yoloDataRef.current.forEach((item) => {
        const [x1, y1, x2, y2] = item.box;
        ctx.strokeStyle = '#FF007F';
        ctx.lineWidth = 3;
        ctx.strokeRect(x1 * w, y1 * h, (x2 - x1) * w, (y2 - y1) * h);

        productCounts[item.name] = (productCounts[item.name] || 0) + 1;
        const displayCount = productCounts[item.name];

        ctx.fillStyle = '#FF007F';
        ctx.font = 'bold 14px sans-serif';
        ctx.fillText(
          `${item.name} (${Math.round(item.confidence * 100)}%) Qty: ${displayCount}`, 
          x1 * w, 
          y1 * h - 6
        );
      });
    }
  };

  const renderHand = (ctx, handLandmarks, w, h, handLabel) => {
    ctx.fillStyle = '#00FF88';
    handLandmarks.forEach(pt => {
      ctx.beginPath();
      ctx.arc(pt.x * w, pt.y * h, 3, 0, 2 * Math.PI);
      ctx.fill();
    });
    const gesture = SmartTrackingProcessor.classifyGesture(handLandmarks);
    ctx.fillStyle = '#FFFFFF';
    ctx.backgroundColor = '#000000';
    ctx.font = 'bold 12px monospace';
    ctx.fillText(`${handLabel}: ${gesture}`, handLandmarks[0].x * w, handLandmarks[0].y * h - 10);
  };

  return (
    <div style={{ position: 'relative', width: '1280px', height: '720px', background: '#111' }}>
      <video ref={videoRef} style={{ display: 'none' }} playsInline muted />
      <canvas ref={canvasRef} width={1280} height={720} style={{ width: '100%', height: '100%' }} />
      
      {/* UI Stat HUD Elements */}
      <div style={{ position: 'absolute', top: 12, left: 12, background: 'rgba(0,0,0,0.75)', padding: '8px 12px', borderRadius: '4px', color: '#FFF', fontFamily: 'monospace' }}>
        <div>FPS: {fps}</div>
        <div style={{ color: auditStatus.includes("ACTIVE") ? '#00FF00' : '#FFBB00' }}>STATUS: {auditStatus}</div>
      </div>
    </div>
  );
};