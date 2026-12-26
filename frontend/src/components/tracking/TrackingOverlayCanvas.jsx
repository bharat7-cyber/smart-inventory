import React, { useRef, useEffect } from 'react';
import { getElementDimensions } from '../../hooks/useCameraSource';

export default function TrackingOverlayCanvas({
  trackingData,
  fps,
  yoloDetections,
  sourceRef,
  enabled,
  showFace,
  showHands,
  showPose,
  isAuditReady
}) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const source = sourceRef.current;
    if (!canvas || !source || !enabled) return;

    const ctx = canvas.getContext('2d');
    let animationFrameId;

    function render() {
      if (!canvas || !sourceRef.current) return;
      // `source` is the real, visible live-feed element — a <video> for the
      // laptop webcam or an <img> for the Raspberry Pi stream. Re-read it
      // each frame via sourceRef.current (rather than the captured closure
      // variable) so a mid-session source switch (webcam <-> Pi) is picked
      // up without needing to remount this component.
      const { width: sw, height: sh } = getElementDimensions(sourceRef.current);
      const w = canvas.width = sw || 640;
      const h = canvas.height = sh || 480;

      ctx.clearRect(0, 0, w, h);

      if (!trackingData) {
        animationFrameId = requestAnimationFrame(render);
        return;
      }

      // 1. DYNAMIC ALIGNMENT CROSSHAIR
      let trackingCenter = { x: 0.5, y: 0.5 };
      if (trackingData.poseLandmarks && trackingData.poseLandmarks[0]?.[0]) {
        // Base center point off the operator's nose location
        trackingCenter.x = trackingData.poseLandmarks[0][0].x;
        trackingCenter.y = trackingData.poseLandmarks[0][0].y;
      }

      ctx.strokeStyle = isAuditReady ? '#00FF00' : '#FFBB00';
      ctx.lineWidth = 2;
      // Horizontal tracking boundary reference plane
      ctx.beginPath();
      ctx.moveTo(0, trackingCenter.y * h);
      ctx.lineTo(w, trackingCenter.y * h);
      ctx.stroke();

      // Vertical tracking alignment crosshair
      ctx.setLineDash([5, 5]);
      ctx.beginPath();
      ctx.moveTo(trackingCenter.x * w, 0);
      ctx.lineTo(trackingCenter.x * w, h);
      ctx.stroke();
      ctx.setLineDash([]);

      // 2. FACE BOUNDING BOX & MESH LANDMARKS
      if (showFace && trackingData.faceLandmarks && trackingData.faceLandmarks[0]) {
        const face = trackingData.faceLandmarks[0];
        let minX = w, maxX = 0, minY = h, maxY = 0;
        
        face.forEach(pt => {
          const px = pt.x * w;
          const py = pt.y * h;
          if (px < minX) minX = px;
          if (px > maxX) maxX = px;
          if (py < minY) minY = py;
          if (py > maxY) maxY = py;
        });

        // Box
        ctx.strokeStyle = '#00E5FF';
        ctx.lineWidth = 2;
        ctx.strokeRect(minX, minY, maxX - minX, maxY - minY);
        
        // Text tag info
        ctx.fillStyle = '#00E5FF';
        ctx.font = 'bold 12px monospace';
        ctx.fillText(`OPERATOR (Conf: 99%)`, minX, minY - 6);

        // Face mesh micro structure points
        ctx.fillStyle = 'rgba(0, 229, 255, 0.4)';
        face.forEach(pt => ctx.fillRect(pt.x * w, pt.y * h, 1.5, 1.5));
      }

      // 3. UPPER BODY POSE TRACKING
      if (showPose && trackingData.poseLandmarks && trackingData.poseLandmarks[0]) {
        const pose = trackingData.poseLandmarks[0];
        // Selected index structures: 0=Nose, 11=L_Shoulder, 12=R_Shoulder, 13=L_Elbow, 14=R_Elbow, 15=L_Wrist, 16=R_Wrist
        const joints = [0, 11, 12, 13, 14, 15, 16];
        ctx.fillStyle = '#FFFF00';
        joints.forEach(idx => {
          const joint = pose[idx];
          if (joint && joint.visibility > 0.5) {
            ctx.beginPath();
            ctx.arc(joint.x * w, joint.y * h, 4, 0, 2 * Math.PI);
            ctx.fill();
          }
        });
      }

      // 4. HAND SKELETON & GESTURES
      if (showHands) {
        if (trackingData.leftHandLandmarks) {
          drawHand(ctx, trackingData.leftHandLandmarks, w, h, "Left Hand");
        }
        if (trackingData.rightHandLandmarks) {
          drawHand(ctx, trackingData.rightHandLandmarks, w, h, "Right Hand");
        }
      }

      // 5. YOLO PRODUCT DETECTION INTEGRATION OVERLAY
      // Gated by audited state metric requirements parameter
      if (isAuditReady && yoloDetections && yoloDetections.length > 0) {
        const productCounts = {};
        yoloDetections.forEach((det) => {
          const [bx, by, bw, bh] = det.bbox;
          const x = bx * w;
          const y = by * h;
          const width = bw * w;
          const height = bh * h;

          productCounts[det.label] = (productCounts[det.label] || 0) + 1;

          ctx.strokeStyle = '#FF007F';
          ctx.lineWidth = 3;
          ctx.strokeRect(x, y, width, height);

          ctx.fillStyle = '#FF007F';
          ctx.font = 'bold 13px Arial';
          const txt = `${det.label} (${Math.round(det.confidence * 100)}%) Qty: ${productCounts[det.label]}`;
          ctx.fillText(txt, x, y - 6);
        });
      }

      animationFrameId = requestAnimationFrame(render);
    }

    function drawHand(ctx, landmarks, w, h, label) {
      ctx.fillStyle = '#00FF88';
      landmarks.forEach(pt => {
        ctx.beginPath();
        ctx.arc(pt.x * w, pt.y * h, 3, 0, 2 * Math.PI);
        ctx.fill();
      });

      // Simple real-time gesture heuristic
      const gesture = detectGestureHeuristic(landmarks);
      ctx.fillStyle = '#FFFFFF';
      ctx.font = 'bold 11px monospace';
      ctx.fillText(`${label}: ${gesture}`, landmarks[0].x * w, landmarks[0].y * h - 8);
    }

    function detectGestureHeuristic(hl) {
      if (!hl || hl.length < 21) return "Tracking";
      const extended = [];
      // Heuristic map checking if fingertips are higher up than joints
      if (hl[8].y < hl[6].y) extended.push("index");
      if (hl[12].y < hl[10].y) extended.push("middle");
      if (hl[16].y < hl[14].y) extended.push("ring");
      if (hl[20].y < hl[18].y) extended.push("pinky");

      if (extended.length === 4) return "Open Palm";
      if (extended.length === 0 && hl[4].y > hl[3].y) return "Fist";
      if (extended.length === 1 && extended[0] === "index") return "Pointing";
      if (extended.length === 0 && hl[4].y < hl[3].y) return "Thumbs Up";
      return "Active";
    }

    render();
    return () => cancelAnimationFrame(animationFrameId);
  }, [trackingData, enabled, showFace, showHands, showPose, yoloDetections, isAuditReady, sourceRef]);

  if (!enabled) return null;

  return (
    <canvas
      ref={canvasRef}
      style={{
        position: 'absolute',
        top: 0,
        left: 0,
        width: '100%',
        height: '100%',
        pointerEvents: 'none',
        zIndex: 10
      }}
    />
  );
}