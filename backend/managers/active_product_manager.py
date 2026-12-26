"""
services/cv/active_product_manager.py

In-memory singleton manager that tracks active and paused product state
per invoice for the barcode-guided detection workflow.

State is intentionally kept in process memory (not DB) to provide
zero-latency reads during high-frequency frame processing. The DB
remains the source of truth for persistence; this manager mirrors
only the transient activation state that the detection loop needs.

Internal state shape per invoice_id:
{
    <invoice_id>: {
        "active_item_id":    int | None,
        "active_product_name": str | None,
        "paused_items": {
            <item_id>: {
                "product_name": str,
                "count":        int,   # saved detected_qty at pause time
            }
        }
    }
}
"""

from __future__ import annotations

import threading
from typing import Dict, Optional, TypedDict

from core.logger import logger


# ── TypedDict helpers ────────────────────────────────────────────────────────

class PausedItemState(TypedDict):
    product_name: str
    count: int


class InvoiceState(TypedDict):
    active_item_id: Optional[int]
    active_product_name: Optional[str]
    paused_items: Dict[int, PausedItemState]


# ── Manager ──────────────────────────────────────────────────────────────────

class ActiveProductManager:
    """
    Thread-safe singleton that manages which product is currently active
    for YOLO detection within a given invoice verification session.

    One invoice can have exactly one active item at a time.  All other
    items in the same invoice may be paused (their counts are preserved
    here until they are resumed or the invoice is cleared).

    Usage
    -----
    Import the module-level singleton::

        from services.cv.active_product_manager import active_product_manager

    Then call the relevant method from an async route or service.
    The manager itself is synchronous; it is safe to call from async
    contexts because every method completes in O(1) without I/O.
    """

    def __init__(self) -> None:
        # {invoice_id: InvoiceState}
        self._state: Dict[int, InvoiceState] = {}
        self._lock = threading.Lock()

    # ── Private helpers ──────────────────────────────────────────────────────

    def _ensure_invoice(self, invoice_id: int) -> InvoiceState:
        """Return the state dict for invoice_id, creating it if absent."""
        if invoice_id not in self._state:
            self._state[invoice_id] = InvoiceState(
                active_item_id=None,
                active_product_name=None,
                paused_items={},
            )
        return self._state[invoice_id]

    # ── Public API ───────────────────────────────────────────────────────────

    def set_active_product(
        self,
        invoice_id: int,
        item_id: int,
        product_name: str,
        resume_count: int = 0,
    ) -> None:
        """
        Mark *item_id* as the active product for *invoice_id*.

        Any currently active item for this invoice is NOT paused here —
        callers must explicitly call :meth:`pause_current_product` first
        if they need the previous count saved before switching.

        Parameters
        ----------
        invoice_id:
            The invoice being verified.
        item_id:
            The ``InvoiceItem.id`` that is now active.
        product_name:
            Human-readable name used to filter YOLO detections.
        resume_count:
            The count to seed the detection counter with (0 for a fresh
            activation, or the previously saved count when resuming).
        """
        with self._lock:
            state = self._ensure_invoice(invoice_id)
            state["active_item_id"] = item_id
            state["active_product_name"] = product_name
            # Remove from paused set if it was there
            state["paused_items"].pop(item_id, None)

        logger.info(
            "ActiveProductManager | invoice={} | activated item_id={} product='{}' resume_count={}",
            invoice_id,
            item_id,
            product_name,
            resume_count,
        )

    def pause_current_product(
        self,
        invoice_id: int,
        current_count: int,
    ) -> Optional[int]:
        """
        Pause the currently active product for *invoice_id* and save its
        *current_count* so it can be resumed later.

        Parameters
        ----------
        invoice_id:
            The invoice whose active product should be paused.
        current_count:
            The live count to persist in the paused state
            (typically ``detection_service.counter.count``).

        Returns
        -------
        int | None
            The ``item_id`` that was paused, or ``None`` if there was no
            active product for this invoice.
        """
        with self._lock:
            state = self._ensure_invoice(invoice_id)
            item_id = state["active_item_id"]
            product_name = state["active_product_name"]

            if item_id is None:
                logger.debug(
                    "ActiveProductManager | invoice={} | pause_current: nothing active",
                    invoice_id,
                )
                return None

            state["paused_items"][item_id] = PausedItemState(
                product_name=product_name or "",
                count=current_count,
            )
            state["active_item_id"] = None
            state["active_product_name"] = None

        logger.info(
            "ActiveProductManager | invoice={} | paused item_id={} product='{}' at count={}",
            invoice_id,
            item_id,
            product_name,
            current_count,
        )
        return item_id

    def resume_product(
        self,
        invoice_id: int,
        item_id: int,
    ) -> Optional[int]:
        """
        Retrieve the saved count for a previously paused *item_id* and
        promote it back to active status.

        This method both reads the saved count *and* updates the active
        state atomically, so the caller can safely pass the returned count
        directly to ``detection_service.counter.count``.

        Parameters
        ----------
        invoice_id:
            The invoice context.
        item_id:
            The ``InvoiceItem.id`` to resume.

        Returns
        -------
        int | None
            The saved detection count if the item was previously paused,
            or ``None`` if no paused state was found (indicating a fresh
            activation should start from 0).
        """
        with self._lock:
            state = self._ensure_invoice(invoice_id)
            paused = state["paused_items"].get(item_id)

            if paused is None:
                logger.debug(
                    "ActiveProductManager | invoice={} | resume item_id={}: not in paused set",
                    invoice_id,
                    item_id,
                )
                return None

            saved_count = paused["count"]
            product_name = paused["product_name"]

            # Promote to active
            state["active_item_id"] = item_id
            state["active_product_name"] = product_name
            del state["paused_items"][item_id]

        logger.info(
            "ActiveProductManager | invoice={} | resumed item_id={} product='{}' at count={}",
            invoice_id,
            item_id,
            product_name,
            saved_count,
        )
        return saved_count

    def get_active_product(self, invoice_id: int) -> Optional[str]:
        """
        Return the product name currently active for *invoice_id*, or
        ``None`` if no product is active.
        """
        with self._lock:
            state = self._state.get(invoice_id)
            if state is None:
                return None
            return state["active_product_name"]

    def get_active_item(self, invoice_id: int) -> Optional[int]:
        """
        Return the ``InvoiceItem.id`` currently active for *invoice_id*,
        or ``None`` if no item is active.
        """
        with self._lock:
            state = self._state.get(invoice_id)
            if state is None:
                return None
            return state["active_item_id"]

    def get_saved_count(self, invoice_id: int, item_id: int) -> Optional[int]:
        """
        Return the saved detection count for a paused *item_id* without
        modifying any state, or ``None`` if no saved count exists.

        Useful for pre-flight checks before committing a resume operation.
        """
        with self._lock:
            state = self._state.get(invoice_id)
            if state is None:
                return None
            paused = state["paused_items"].get(item_id)
            return paused["count"] if paused else None

    def is_paused(self, invoice_id: int, item_id: int) -> bool:
        """
        Return ``True`` if *item_id* is currently in the paused set for
        *invoice_id*.
        """
        with self._lock:
            state = self._state.get(invoice_id)
            if state is None:
                return False
            return item_id in state["paused_items"]

    def get_all_paused_items(self, invoice_id: int) -> Dict[int, PausedItemState]:
        """
        Return a shallow copy of the paused items dict for *invoice_id*.
        Returns an empty dict if the invoice has no tracked state.
        """
        with self._lock:
            state = self._state.get(invoice_id)
            if state is None:
                return {}
            return dict(state["paused_items"])

    def clear_invoice_state(self, invoice_id: int) -> None:
        """
        Remove all in-memory state for *invoice_id*.

        Call this when an invoice is finalised or cancelled to free
        memory and prevent stale state from leaking into the next session.
        """
        with self._lock:
            removed = self._state.pop(invoice_id, None)

        if removed is not None:
            logger.info(
                "ActiveProductManager | invoice={} | state cleared (had active_item={} paused_count={})",
                invoice_id,
                removed.get("active_item_id"),
                len(removed.get("paused_items", {})),
            )
        else:
            logger.debug(
                "ActiveProductManager | invoice={} | clear_invoice_state: no state found",
                invoice_id,
            )

    def debug_dump(self, invoice_id: int) -> dict:
        """
        Return a serialisable snapshot of the state for *invoice_id*.
        Intended for debugging endpoints only — do not expose in production.
        """
        with self._lock:
            state = self._state.get(invoice_id)
            if state is None:
                return {"invoice_id": invoice_id, "state": None}
            return {
                "invoice_id": invoice_id,
                "active_item_id": state["active_item_id"],
                "active_product_name": state["active_product_name"],
                "paused_items": {
                    str(k): {"product_name": v["product_name"], "count": v["count"]}
                    for k, v in state["paused_items"].items()
                },
            }


# ── Module-level singleton ───────────────────────────────────────────────────

active_product_manager = ActiveProductManager()
