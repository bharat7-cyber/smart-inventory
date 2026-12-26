import { FilesetResolver, Holistic } from '@mediapipe/tasks-vision';

/**
 * Handles initialization and tracking logic for MediaPipe Vision tasks
 * and dynamic hardware/user alignment lines using EMA (Exponential Moving Average).
 */
export class SmartTrackingProcessor {
  constructor() {
    this.holistic = null;
    this.isReady = false;
    this.smoothedCenter = { x: 0.5, y: 0.5 };
    this.emaAlpha = 0.15; // Smooths out erratic user movements
    this.stabilityDuration = 2000; // 2 seconds target
    this.stabilityStartTime = null;
    this.isUserStable = false;
  }

  async initialize(onResultsCallback) {
    const vision = await FilesetResolver.forVisionTasks(
      "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.8/wasm"
    );
    
    // Using Holistic as it bundles Face, Hands, and Pose into a single synchronized graph optimization
    this.holistic = await Holistic.createFromOptions(vision, {
      numModes: 1,
      runningMode: "VIDEO",
      modelAssetPath: "https://storage.googleapis.com/mediapipe-models/holistic_landmarker/holistic_landmarker_full/float16/latest/holistic_landmarker_full.task"
    });

    this.onResults = onResultsCallback;
    this.isReady = true;
  }

  processFrame(videoElement, timestamp) {
    if (!this.isReady || !this.holistic) return;
    
    const results = this.holistic.detectForVideo(videoElement, timestamp);
    const processedMetrics = this.analyzeMetrics(results);
    this.onResults({ trackingData: results, metrics: processedMetrics });
  }

  analyzeMetrics(results) {
    let currentCenter = { x: 0.5, y: 0.5 };
    let personVisible = false;

    // Use Pose Nose or Face bounding Box center to calculate tracking alignment
    if (results.poseLandmarks && results.poseLandmarks[0]) {
      const nose = results.poseLandmarks[0][0]; // Landmark 0 is Nose
      if (nose && nose.visibility > 0.5) {
        currentCenter.x = nose.x;
        currentCenter.y = nose.y;
        personVisible = true;
      }
    }

    // Dynamic Tracking Center filtering via EMA
    this.smoothedCenter.x = this.emaAlpha * currentCenter.x + (1 - this.emaAlpha) * this.smoothedCenter.x;
    this.smoothedCenter.y = this.emaAlpha * currentCenter.y + (1 - this.emaAlpha) * this.smoothedCenter.y;

    // Audit State Verification (Face detected + Person Visible + Stable 2 Seconds)
    const hasFace = results.faceLandmarks && results.faceLandmarks[0] && results.faceLandmarks[0].length > 0;
    
    if (hasFace && personVisible) {
      if (!this.stabilityStartTime) {
        this.stabilityStartTime = Date.now();
      } else if (Date.now() - this.stabilityStartTime >= this.stabilityDuration) {
        this.isUserStable = true;
      }
    } else {
      this.stabilityStartTime = null;
      this.isUserStable = false;
    }

    return {
      alignmentCenter: this.smoothedCenter,
      isAuditReady: this.isUserStable,
      stabilityProgress: this.stabilityStartTime ? Math.min((Date.now() - this.stabilityStartTime) / this.stabilityDuration, 1.0) : 0
    };
  }

  static classifyGesture(handLandmarks) {
    if (!handLandmarks || handLandmarks.length < 21) return "Unknown";
    
    // Simple heuristic-based robust geometric gesture detector
    const tips = [4, 8, 12, 16, 20];
    const pips = [3, 6, 10, 14, 18];
    
    let extendedFingers = 0;
    for (let i = 1; i < 5; i++) {
      if (handLandmarks[tips[i]].y < handLandmarks[pips[i]].y) {
        extendedFingers++;
      }
    }

    const thumbExtended = handLandmarks[tips[0]].x > handLandmarks[pips[0]].x; // Basic orientation check

    if (extendedFingers === 4) return "Open Palm";
    if (extendedFingers === 0 && !thumbExtended) return "Fist";
    if (extendedFingers === 1 && handLandmarks[8].y < handLandmarks[6].y) return "Pointing";
    if (thumbExtended && extendedFingers === 0 && handLandmarks[4].y < handLandmarks[3].y) return "Thumbs Up";

    return "Tracking";
  }
}