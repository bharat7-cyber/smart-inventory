"""
api/routes/copilot.py

AI Copilot router — exposes exactly the five endpoints the frontend calls:

    GET    /api/copilot/context   → inventory context snapshot
    GET    /api/copilot/history   → in-memory conversation history
    DELETE /api/copilot/history   → clear conversation history
    POST   /api/copilot/chat      → chat (multi-turn, intent-routed)
    POST   /api/copilot/action    → quick action dispatcher

The old rule-based helper endpoints (/summary, /low-stock, etc.) are
preserved below as they may be used by other UI code or tooling.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from db.database import get_db
from models.schemas import (
    CopilotChatRequest,
    CopilotChatResponse,
    CopilotActionRequest,
    CopilotContextResponse,
)
from services.ai.copilot_service import (
    # New endpoint handlers
    get_context,
    get_history,
    clear_history,
    chat,
    run_action,
    # Legacy rule-based helpers (kept for backward compat)
    get_inventory_summary,
    get_low_stock,
    get_expiry_summary,
    get_dead_stock_summary,
    get_reorder_suggestions,
    product_lookup,
    get_dashboard_insights,
    get_fast_moving,
    get_shelf_health,
    handle_chat,
)
from pydantic import BaseModel
from fastapi import Query

router = APIRouter(prefix="/copilot", tags=["Copilot"])


# ══════════════════════════════════════════════════════════════════════════════
# NEW ENDPOINTS — required by CopilotPage.jsx / api.js
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/context", response_model=CopilotContextResponse)
async def copilot_context(db: AsyncSession = Depends(get_db)):
    """
    Return a lightweight inventory snapshot shown in the copilot context bar.
    Called on page mount and when the user clicks "Sync Context".
    """
    return await get_context(db)


@router.get("/history")
async def copilot_history():
    """
    Return the in-memory conversation history as a list of message objects.
    Frontend hydrates chat bubbles from this on page load.
    """
    return await get_history()


@router.delete("/history")
async def copilot_clear_history():
    """
    Wipe in-memory conversation history.
    Frontend calls this when the user clicks "Clear".
    """
    return await clear_history()


@router.post("/chat", response_model=CopilotChatResponse)
async def copilot_chat(
    request: CopilotChatRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Main chat endpoint.
    Accepts the full conversation history + optional inventory context snapshot.
    Routes the last user message to the rule-based intent engine and returns
    { reply, intent, suggested_actions }.
    """
    return await chat(db, request.messages, request.context)


@router.post("/action", response_model=CopilotChatResponse)
async def copilot_action(
    request: CopilotActionRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Quick-action dispatcher.
    Maps action identifier strings (e.g. "low_stock", "run_analysis") to
    rule-based service calls and returns the same envelope as /chat.
    """
    return await run_action(db, request.action, request.payload)


# ══════════════════════════════════════════════════════════════════════════════
# LEGACY ENDPOINTS — preserved for backward compatibility
# ══════════════════════════════════════════════════════════════════════════════

class _ChatRequest(BaseModel):
    message: str


@router.get("/summary")
async def inventory_summary(db: AsyncSession = Depends(get_db)):
    return await get_inventory_summary(db)


@router.get("/low-stock")
async def low_stock(db: AsyncSession = Depends(get_db)):
    return await get_low_stock(db)


@router.get("/expiry")
async def expiry_summary(db: AsyncSession = Depends(get_db)):
    return await get_expiry_summary(db)


@router.get("/dead-stock")
async def dead_stock_summary(db: AsyncSession = Depends(get_db)):
    return await get_dead_stock_summary(db)


@router.get("/reorder-suggestions")
async def reorder_suggestions(db: AsyncSession = Depends(get_db)):
    return await get_reorder_suggestions(db)


@router.get("/product-lookup")
async def lookup(
    q: str = Query(..., description="Barcode value or product name"),
    db: AsyncSession = Depends(get_db),
):
    return await product_lookup(db, q)


@router.get("/insights")
async def dashboard_insights(db: AsyncSession = Depends(get_db)):
    return await get_dashboard_insights(db)


@router.get("/fast-moving")
async def fast_moving(db: AsyncSession = Depends(get_db)):
    return await get_fast_moving(db)


@router.get("/shelf-health")
async def shelf_health(db: AsyncSession = Depends(get_db)):
    return await get_shelf_health(db)
