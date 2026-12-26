/**
 * useMediaPipeTracking.js
 * --------------------------------------------------
 * Custom React hook that initialises and runs MediaPipe
 * FaceMesh, Hands, and Pose directly on the live camera-feed element
 * produced by useCameraSource — a real, visible <video> (laptop webcam) or
 * <img> (Raspberry Pi MJPEG stream). There is no intermediate mirror
 * canvas: MediaPipe reads straight off whichever element is on screen.
 *
 * Returns:
 *   trackingData  – latest detection results
 *   fps           – current frames-per-second
 *   isReady       – all models loaded
 *   loadingStatus – human-readable loading state string
 *
 * USAGE
 *   const { trackingData, fps, isReady } = useMediaPipeTracking(sourceRef, active, isSourceReady);
 *
 *   `sourceRef` is a ref to the element MediaPipe pulls frames from. It is
 *   source-agnostic — MediaPipe's `.send({ image })` accepts an
 *   HTMLVideoElement, HTMLImageElement, or HTMLCanvasElement. In this app it
 *   is always the unified <canvas> produced by useCameraSource, so this hook
 *   never needs to know whether the underlying feed is the laptop webcam or
 *   the Raspberry Pi stream — that distinction is fully resolved upstream.
 *
 *   `isSourceReady` gates the send loop: true once the live element has
 *   real, decoded pixels available (video metadata loaded / image
 *   decoded), so we don't waste cycles — or feed MediaPipe blank frames —
 *   before the feed is actually live.
 *
 * DEPS (loaded from CDN via the loader helper, no npm install needed):
 *   @mediapipe/face_mesh, @mediapipe/hands, @mediapipe/pose,
 *   @mediapipe/camera_utils, @mediapipe/drawing_utils
 */

import { useEffect, useRef, useState, useCallback } from 'react';
import { recognizeGesture, GESTURE_META } from '../utils/GestureEngine';

// ─── CDN script loader ──────────────────────────────────────────────────────
const CDN = 'https://cdn.jsdelivr.net/npm';

function loadScript(src) {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[src="${src}"]`)) {
      resolve();
      return;
    }
    const s = document.createElement('script');
    s.src = src;
    s.crossOrigin = 'anonymous';
    s.onload = resolve;
    s.onerror = () => reject(new Error(`Failed to load ${src}`));
    document.head.appendChild(s);
  });
}

async function loadMediaPipeScripts(onStatus) {
  const scripts = [
    `${CDN}/@mediapipe/camera_utils/camera_utils.js`,
    `${CDN}/@mediapipe/drawing_utils/drawing_utils.js`,
    `${CDN}/@mediapipe/face_mesh/face_mesh.js`,
    `${CDN}/@mediapipe/hands/hands.js`,
    `${CDN}/@mediapipe/pose/pose.js`,
  ];

  for (let i = 0; i < scripts.length; i++) {
    onStatus?.(`Loading model ${i + 1}/${scripts.length}…`);
    await loadScript(scripts[i]);
  }
}

// ─── FPS tracker ────────────────────────────────────────────────────────────
class FPSCounter {
  constructor(windowSize = 30) {
    this.times = [];
    this.windowSize = windowSize;
  }
  tick() {
    const now = performance.now();
    this.times.push(now);
    if (this.times.length > this.windowSize) this.times.shift();
    if (this.times.length < 2) return 0;
    const elapsed = (this.times[this.times.length - 1] - this.times[0]) / 1000;
    return Math.round((this.times.length - 1) / elapsed);
  }
}

// ─── Hook ────────────────────────────────────────────────────────────────────
export function useMediaPipeTracking(sourceRef, active = true, isSourceReady = true) {
  const [trackingData, setTrackingData] = useState({
    // FIX 1a: faceLandmarks is multiFaceLandmarks (array of face arrays),
    //         NOT [0] (single face). Consumers index as trackingData.faceLandmarks[0].
    faceLandmarks: null,
    // FIX 1b: poseLandmarks is [[...landmarks]] so consumers can access
    //         trackingData.poseLandmarks[0] for the first person's joints.
    poseLandmarks: null,
    // FIX 1c: leftHandLandmarks / rightHandLandmarks are direct landmark
    //         arrays (derived from multiHandedness), matching what
    //         TrackingOverlayCanvas and BarcodeVerificationPage read.
    leftHandLandmarks: null,
    rightHandLandmarks: null,
    // Raw results preserved for any future consumers.
    handResults: null,
    poseResults: null,
    gestures: [],
    timestamp: 0,
  });
  const [fps, setFps] = useState(0);
  const [isReady, setIsReady] = useState(false);
  const [loadingStatus, setLoadingStatus] = useState('Initialising…');

  const fpsCounter = useRef(new FPSCounter());
  const faceMeshRef = useRef(null);
  const handsRef = useRef(null);
  const poseRef = useRef(null);
  const pendingRef = useRef({ face: null, hands: null, pose: null });
  const mergeTimerRef = useRef(null);
  // FIX 3: Store animId in a ref so the outer useEffect cleanup can reach it
  //        and call cancelAnimationFrame properly.
  const animIdRef = useRef(null);
  const activeRef = useRef(active);
  activeRef.current = active;
  // Mirrors isSourceReady into a ref so the frame loop (defined once per
  // effect run) always reads the current value without needing to restart.
  const sourceReadyRef = useRef(isSourceReady);
  sourceReadyRef.current = isSourceReady;

  // Merge results from the three async pipelines and emit one combined update.
  const mergeAndEmit = useCallback(() => {
    const { face, hands, pose } = pendingRef.current;

    // Derive gestures and split hand landmarks by side from multiHandedness.
    const gestures = [];
    let leftHandLandmarks = null;
    let rightHandLandmarks = null;

    const handLandmarks = hands?.multiHandLandmarks || [];
    const handedness = hands?.multiHandedness || [];

    handLandmarks.forEach((lm, i) => {
      const gesture = recognizeGesture(lm);
      const meta = GESTURE_META[gesture] ?? { label: gesture, emoji: '❓', color: '#94a3b8' };
      gestures.push({ handIndex: i, gesture, meta });

      // FIX 1c: Derive left/right from MediaPipe's multiHandedness labels.
      const label = handedness[i]?.label;
      if (label === 'Left') leftHandLandmarks = lm;
      else if (label === 'Right') rightHandLandmarks = lm;
    });

    const currentFps = fpsCounter.current.tick();
    setFps(currentFps);

    setTrackingData({
      // FIX 1a: Emit the full multiFaceLandmarks array (array of face arrays)
      //         so consumers can index trackingData.faceLandmarks[0].
      faceLandmarks: face?.multiFaceLandmarks ?? null,

      // FIX 1b: Wrap poseLandmarks in an outer array so consumers can use
      //         trackingData.poseLandmarks[0] for the first person's joints.
      poseLandmarks: pose?.poseLandmarks ? [pose.poseLandmarks] : null,

      // FIX 1c: Explicit left/right hand landmark arrays.
      leftHandLandmarks,
      rightHandLandmarks,

      // Raw results preserved for future consumers.
      handResults: hands ?? null,
      poseResults: pose ?? null,
      gestures,
      timestamp: performance.now(),
    });
  }, []);

  useEffect(() => {
    if (!active) return;

    let cancelled = false;

    (async () => {
      try {
        await loadMediaPipeScripts(setLoadingStatus);
        if (cancelled) return;

        setLoadingStatus('Starting FaceMesh…');
        const faceMesh = new window.FaceMesh({
          locateFile: (f) => `${CDN}/@mediapipe/face_mesh/${f}`,
        });
        faceMesh.setOptions({
          maxNumFaces: 2,
          refineLandmarks: true,
          minDetectionConfidence: 0.5,
          minTrackingConfidence: 0.5,
        });
        faceMesh.onResults((results) => {
          if (!activeRef.current) return;
          pendingRef.current.face = results;
          clearTimeout(mergeTimerRef.current);
          mergeTimerRef.current = setTimeout(mergeAndEmit, 0);
        });
        await faceMesh.initialize();
        faceMeshRef.current = faceMesh;

        setLoadingStatus('Starting Hands…');
        const hands = new window.Hands({
          locateFile: (f) => `${CDN}/@mediapipe/hands/${f}`,
        });
        hands.setOptions({
          maxNumHands: 2,
          modelComplexity: 1,
          minDetectionConfidence: 0.7,
          minTrackingConfidence: 0.5,
        });
        hands.onResults((results) => {
          if (!activeRef.current) return;
          pendingRef.current.hands = results;
        });
        await hands.initialize();
        handsRef.current = hands;

        setLoadingStatus('Starting Pose…');
        const pose = new window.Pose({
          locateFile: (f) => `${CDN}/@mediapipe/pose/${f}`,
        });
        pose.setOptions({
          modelComplexity: 1,
          smoothLandmarks: true,
          enableSegmentation: false,
          minDetectionConfidence: 0.5,
          minTrackingConfidence: 0.5,
        });
        pose.onResults((results) => {
          if (!activeRef.current) return;
          pendingRef.current.pose = results;
        });
        await pose.initialize();
        poseRef.current = pose;

        setLoadingStatus('Starting camera loop…');
        if (cancelled) return;
        if (!sourceRef.current) return;

        // Frame loop — send each frame to all three models. We re-read
        // sourceRef.current on every tick (rather than capturing it once)
        // because the underlying element can change identity at runtime —
        // switching the camera source between the laptop webcam and the
        // Raspberry Pi stream swaps in a different <video>/<img> DOM node
        // without remounting this hook.
        async function processFrame() {
          if (cancelled || !activeRef.current) return;
          const source = sourceRef.current;
          if (source && sourceReadyRef.current) {
            await Promise.all([
              faceMeshRef.current?.send({ image: source }),
              handsRef.current?.send({ image: source }),
              poseRef.current?.send({ image: source }),
            ]);
          }
          // FIX 3: Write animId into the ref so the outer cleanup can cancel it.
          animIdRef.current = requestAnimationFrame(processFrame);
        }

        // No source-specific "loadeddata" event to wait on here — the loop
        // starts immediately and simply no-ops (still scheduling the next
        // frame) until sourceReadyRef flips true.
        if (!cancelled) processFrame();

        setIsReady(true);
        setLoadingStatus('Ready');
      } catch (err) {
        console.error('[MediaPipe] init error:', err);
        setLoadingStatus(`Error: ${err.message}`);
      }
    })();

    return () => {
      cancelled = true;
      // FIX 3: animIdRef is now in scope here — frame loop is properly cancelled.
      cancelAnimationFrame(animIdRef.current);
      clearTimeout(mergeTimerRef.current);
      faceMeshRef.current?.close();
      handsRef.current?.close();
      poseRef.current?.close();
      setIsReady(false);
    };
  }, [active, sourceRef, mergeAndEmit]);

  return { trackingData, fps, isReady, loadingStatus };
}
