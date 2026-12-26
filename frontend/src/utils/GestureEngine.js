/**
 * GestureEngine.js
 * Pure gesture recognition from MediaPipe Hands landmark data.
 * No side effects — takes landmarks, returns gesture label.
 *
 * Hand landmark indices (MediaPipe):
 *   0=WRIST, 1-4=THUMB, 5-8=INDEX, 9-12=MIDDLE, 13-16=RING, 17-20=PINKY
 *   TIP = [4,8,12,16,20], PIP = [3,7,11,15,19], MCP = [2,6,10,14,18]
 */

const FINGER_TIPS = [4, 8, 12, 16, 20];
const FINGER_PIPS = [3, 7, 11, 15, 19];
const FINGER_MCPS = [2, 6, 10, 14, 18];

/** Euclidean distance between two landmarks {x,y} */
function dist(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

/**
 * Returns true if a finger (by index 0–4) is extended.
 * Thumb uses x-axis divergence from palm; others use y-axis TIP vs PIP.
 */
function isFingerExtended(lm, fingerIdx) {
  if (fingerIdx === 0) {
    // Thumb: compare TIP x vs MCP x accounting for hand side
    const tip = lm[FINGER_TIPS[0]];
    const mcp = lm[FINGER_MCPS[0]];
    const wrist = lm[0];
    // If wrist.x < index MCP.x, right hand; thumb tip further right = extended
    const isRightHand = wrist.x < lm[5].x;
    return isRightHand ? tip.x > mcp.x : tip.x < mcp.x;
  }
  // Others: TIP y should be above PIP y (smaller y = higher on screen)
  return lm[FINGER_TIPS[fingerIdx]].y < lm[FINGER_PIPS[fingerIdx]].y;
}

/** Returns array of 5 booleans: [thumb, index, middle, ring, pinky] extended */
function getExtendedFingers(lm) {
  return [0, 1, 2, 3, 4].map((i) => isFingerExtended(lm, i));
}

/** Count extended fingers */
function countExtended(extended) {
  return extended.filter(Boolean).length;
}

/**
 * Recognize gesture from a single hand's landmarks.
 * Returns one of:
 *   'thumbs_up' | 'thumbs_down' | 'pointing' | 'peace' |
 *   'open_palm' | 'fist' | 'ok' | 'rock' | 'unknown'
 */
export function recognizeGesture(landmarks) {
  if (!landmarks || landmarks.length < 21) return 'unknown';

  const lm = landmarks;
  const ext = getExtendedFingers(lm);
  const [thumb, index, middle, ring, pinky] = ext;
  const total = countExtended(ext);

  // FIST — no fingers extended
  if (total === 0) return 'fist';

  // OPEN PALM — all 5 extended
  if (total === 5) return 'open_palm';

  // THUMBS UP — only thumb up, all fingers curled
  if (thumb && !index && !middle && !ring && !pinky) {
    const thumbTip = lm[4];
    const wrist = lm[0];
    if (thumbTip.y < wrist.y) return 'thumbs_up';
    return 'thumbs_down';
  }

  // POINTING — only index extended
  if (!thumb && index && !middle && !ring && !pinky) return 'pointing';

  // PEACE / VICTORY — index + middle
  if (!thumb && index && middle && !ring && !pinky) return 'peace';

  // ROCK — index + pinky, middle + ring down
  if (!thumb && index && !middle && !ring && pinky) return 'rock';

  // OK — thumb + index tip close, others extended
  if (thumb && index && !middle && !ring && !pinky) {
    const tipDist = dist(lm[4], lm[8]);
    if (tipDist < 0.07) return 'ok';
  }

  // THREE — index + middle + ring
  if (!thumb && index && middle && ring && !pinky) return 'three';

  // FOUR — all except thumb
  if (!thumb && index && middle && ring && pinky) return 'four';

  return 'unknown';
}

/** Map gesture label → display name + emoji */
export const GESTURE_META = {
  thumbs_up:    { label: 'Thumbs Up',    emoji: '👍', color: '#22c55e' },
  thumbs_down:  { label: 'Thumbs Down',  emoji: '👎', color: '#ef4444' },
  pointing:     { label: 'Pointing',     emoji: '👆', color: '#3b82f6' },
  peace:        { label: 'Peace',        emoji: '✌️',  color: '#a855f7' },
  open_palm:    { label: 'Open Palm',    emoji: '🖐️',  color: '#f59e0b' },
  fist:         { label: 'Fist',         emoji: '✊',  color: '#64748b' },
  ok:           { label: 'OK',           emoji: '👌',  color: '#10b981' },
  rock:         { label: 'Rock',         emoji: '🤘',  color: '#ec4899' },
  three:        { label: 'Three',        emoji: '3️⃣',  color: '#06b6d4' },
  four:         { label: 'Four',         emoji: '4️⃣',  color: '#f97316' },
  unknown:      { label: 'Unknown',      emoji: '❓', color: '#94a3b8' },
};
