"""
services/cv/mobile_relay_store.py

Singleton in-memory store that bridges two independent HTTP connections:
  1. The phone  → POST /api/mobile-camera/ingest/{session_id}  (pushes raw JPEG bytes)
  2. The desktop → GET  /api/detection/video-feed?camera_type=mobile&session_id=X
                        (pulls an MJPEG stream built from those bytes)

Design constraints:
  • Pure Python, no Redis, no file I/O — keeps latency as low as possible.
  • One slot per session_id: only the latest annotated frame is kept.
    The MJPEG generator always sends the most-recent frame, repeating it
    if no new one has arrived yet (matches the Pi / laptop behaviour where
    OpenCV just re-reads the same camera buffer on a slow frame).
  • Thread-safe via asyncio.Event so the MJPEG generator can await a new
    frame without busy-polling.
  • Sessions are explicitly created / destroyed; stale sessions that have
    not received a frame in IDLE_TIMEOUT_S seconds are reaped by a
    background task started from the FastAPI lifespan.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Dict, Optional


# Seconds without an ingest frame before the session is considered dead
IDLE_TIMEOUT_S: float = 30.0


@dataclass
class MobileSession:
    session_id: str
    # Latest annotated JPEG bytes (None until first frame arrives)
    latest_frame: Optional[bytes] = None
    # Fired every time a new frame is stored; the MJPEG generator awaits it
    frame_event: asyncio.Event = field(default_factory=asyncio.Event)
    # Wall-clock time of the last received frame
    last_seen: float = field(default_factory=time.monotonic)
    # Set to False to signal the MJPEG generator to stop
    active: bool = True


class MobileRelayStore:
    """
    Process-wide singleton.  Import `mobile_relay_store` from this module.
    """

    def __init__(self) -> None:
        self._sessions: Dict[str, MobileSession] = {}
        self._lock = asyncio.Lock()

    # ── Session lifecycle ────────────────────────────────────────────────────

    async def create_session(self, session_id: str) -> MobileSession:
        """Create (or reset) a session slot and return it."""
        async with self._lock:
            session = MobileSession(session_id=session_id)
            self._sessions[session_id] = session
            return session

    async def close_session(self, session_id: str) -> None:
        """Deactivate and remove a session."""
        async with self._lock:
            session = self._sessions.pop(session_id, None)
            if session:
                session.active = False
                session.frame_event.set()   # unblock any waiting generator

    def get_session(self, session_id: str) -> Optional[MobileSession]:
        """Return a live session or None (no lock needed — read-only)."""
        return self._sessions.get(session_id)

    def list_sessions(self) -> list[str]:
        return list(self._sessions.keys())

    # ── Frame ingestion ──────────────────────────────────────────────────────

    async def push_frame(self, session_id: str, jpeg_bytes: bytes) -> bool:
        """
        Store a new annotated JPEG for this session and wake the generator.
        Returns False if the session does not exist.
        """
        session = self._sessions.get(session_id)
        if session is None or not session.active:
            return False
        session.latest_frame = jpeg_bytes
        session.last_seen = time.monotonic()
        session.frame_event.set()
        session.frame_event.clear()   # reset immediately so next await blocks
        return True

    # ── MJPEG relay generator ────────────────────────────────────────────────

    async def mjpeg_generator(self, session_id: str):
        """
        Async generator that yields MJPEG boundary chunks consumed by a
        FastAPI StreamingResponse.  Blocks (with asyncio.wait_for) waiting
        for the next frame; sends a keepalive comment every ~2 s if idle
        so the browser <img> doesn't time out.

        Usage::
            return StreamingResponse(
                mobile_relay_store.mjpeg_generator(session_id),
                media_type="multipart/x-mixed-replace; boundary=frame",
            )
        """
        WAIT_TIMEOUT = 2.0          # seconds before sending keepalive
        KEEPALIVE = b"--frame\r\nContent-Type: text/plain\r\n\r\n.\r\n"

        session = self._sessions.get(session_id)
        if session is None:
            return

        last_frame: Optional[bytes] = None

        while session.active:
            # Wait for a new frame (or timeout for keepalive)
            try:
                await asyncio.wait_for(
                    _wait_for_event(session.frame_event),
                    timeout=WAIT_TIMEOUT,
                )
            except asyncio.TimeoutError:
                # No new frame — send a harmless keepalive so the TCP
                # connection is not dropped by intermediate proxies
                yield KEEPALIVE
                # Check idle timeout
                if time.monotonic() - session.last_seen > IDLE_TIMEOUT_S:
                    break
                continue

            frame = session.latest_frame
            if frame is None or frame is last_frame:
                continue
            last_frame = frame

            frame_len = len(frame)
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(frame_len).encode() + b"\r\n\r\n" +
                frame + b"\r\n"
            )

    # ── Background reaper ────────────────────────────────────────────────────

    async def reap_idle_sessions(self) -> None:
        """
        Background coroutine — call once from the FastAPI lifespan.
        Closes sessions that have been idle longer than IDLE_TIMEOUT_S.
        """
        while True:
            await asyncio.sleep(10)
            now = time.monotonic()
            stale = [
                sid for sid, sess in list(self._sessions.items())
                if now - sess.last_seen > IDLE_TIMEOUT_S
            ]
            for sid in stale:
                await self.close_session(sid)
                from core.logger import logger   # late import to avoid circular
                logger.info(f"[MobileRelay] Reaped idle session: {sid}")


# ── Helper ───────────────────────────────────────────────────────────────────

async def _wait_for_event(event: asyncio.Event) -> None:
    """Thin coroutine wrapping Event.wait so asyncio.wait_for can cancel it."""
    await event.wait()


# ── Process-wide singleton ───────────────────────────────────────────────────

mobile_relay_store = MobileRelayStore()
