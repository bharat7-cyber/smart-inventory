"""
services/ai/copilot_service.py

Rule-based Inventory Copilot service.
Provides all data-query helpers plus the five new endpoints required by the
AI Copilot frontend:

    GET  /api/copilot/context   → get_context()
    GET  /api/copilot/history   → get_history()
    DELETE /api/copilot/history → clear_history()
    POST /api/copilot/chat      → chat()
    POST /api/copilot/action    → run_action()

History is stored in a process-scoped in-memory list (no DB table required).
All existing rule-based query helpers are preserved and unchanged below.
"""
from __future__ import annotations

from datetime import datetime, date
from typing import Any, Dict, List, Optional

from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    Product,
    BarcodeRecord,
    ExpiryAlert,
    DeadStock,
    Detection,
    Invoice,            # needed for pending invoice count in context
)

# ── Thresholds ──────────────────────────────────────────────────────────────
LOW_STOCK_THRESHOLD      = 20
CRITICAL_STOCK_THRESHOLD = 5


def _now_iso() -> str:
    return datetime.utcnow().isoformat()


# ══════════════════════════════════════════════════════════════════════════════
# IN-MEMORY HISTORY STORE
# One list per process — sufficient for single-server / dev deployments.
# Replace with a Redis / DB store if multi-worker persistence is required.
# ══════════════════════════════════════════════════════════════════════════════

_history: List[Dict[str, Any]] = []   # [{ "role": "user"|"assistant", "content": str, "timestamp": str }]


# ══════════════════════════════════════════════════════════════════════════════
# NEW ENDPOINT HANDLERS  (GET /context, GET /history, DELETE /history,
#                          POST /chat, POST /action)
# ══════════════════════════════════════════════════════════════════════════════

async def get_context(db: AsyncSession) -> Dict[str, Any]:
    """
    Return a lightweight inventory snapshot for the copilot context bar.
    Shape must match what CopilotPage.jsx reads:
        context.total_products
        context.low_stock_count
        context.expiring_soon_count
        context.expired_count
        context.dead_stock_count
        context.pending_invoices
    """
    total_products = (
        await db.execute(select(func.count(Product.id)))
    ).scalar() or 0

    low_stock_count = (
        await db.execute(
            select(func.count(Product.id)).where(
                Product.current_stock > 0,
                Product.current_stock <= LOW_STOCK_THRESHOLD,
            )
        )
    ).scalar() or 0

    expiring_soon_count = (
        await db.execute(
            select(func.count(ExpiryAlert.id)).where(
                ExpiryAlert.alert_type == "expiring_soon",
                ExpiryAlert.is_resolved.is_(False),
            )
        )
    ).scalar() or 0

    expired_count = (
        await db.execute(
            select(func.count(ExpiryAlert.id)).where(
                ExpiryAlert.alert_type == "expired",
                ExpiryAlert.is_resolved.is_(False),
            )
        )
    ).scalar() or 0

    dead_stock_count = (
        await db.execute(
            select(func.count(DeadStock.id)).where(DeadStock.is_dead_stock.is_(True))
        )
    ).scalar() or 0

    # Pending invoices = invoices whose status is not "verified" or "finalized"
    pending_invoices = (
        await db.execute(
            select(func.count(Invoice.id)).where(
                Invoice.status.notin_(["verified", "finalized", "complete"])
            )
        )
    ).scalar() or 0

    return {
        "total_products":     total_products,
        "low_stock_count":    low_stock_count,
        "expiring_soon_count": expiring_soon_count,
        "expired_count":      expired_count,
        "dead_stock_count":   dead_stock_count,
        "pending_invoices":   pending_invoices,
        "generated_at":       _now_iso(),
    }


async def get_history() -> List[Dict[str, Any]]:
    """Return in-memory conversation history (newest-last order)."""
    return list(_history)


async def clear_history() -> Dict[str, Any]:
    """Wipe in-memory conversation history."""
    _history.clear()
    return {"cleared": True, "timestamp": _now_iso()}


# ── Intent detection ────────────────────────────────────────────────────────

_INTENT_MAP: List[tuple] = [
    # (keywords, backend_intent, frontend_navigation_intent)
    (["low stock", "running out", "restock", "stock level", "stock summary"],
        "low_stock",       "view_products"),
    (["expiry", "expired", "expiring", "expir"],
        "expiry",          "view_expiry"),
    (["dead stock", "inactive", "not moving", "dead"],
        "dead_stock",       "view_dead_stock"),
    (["reorder", "order more", "reorder suggestion"],
        "reorder",          "view_products"),
    (["summary", "overview", "total stock"],
        "summary",          "view_products"),
    (["insight", "dashboard", "status", "health check", "full analysis", "complete"],
        "insights",         "run_analysis"),
    (["shelf health", "health score", "health"],
        "shelf_health",     "view_reports"),
    (["fast moving", "popular", "top product", "best selling"],
        "fast_moving",      "view_products"),
    (["pending invoice", "invoice", "delivery", "verification"],
        "invoices",         "view_invoices"),
    (["barcode", "scan"],
        "barcode",          "view_barcode"),
]


def _detect_intent(message: str) -> tuple[Optional[str], Optional[str]]:
    """Return (backend_intent, frontend_nav_intent) or (None, None)."""
    msg = message.lower()
    for keywords, b_intent, f_intent in _INTENT_MAP:
        if any(kw in msg for kw in keywords):
            return b_intent, f_intent
    return None, None


def _format_reply(result: Dict[str, Any]) -> str:
    """
    Convert a rule-based service result dict into a human-readable markdown
    string suitable for the chat bubble renderer in CopilotPage.jsx.
    """
    lines: List[str] = []

    summary = result.get("summary", "")
    if summary:
        lines.append(summary)
        lines.append("")

    insights: List[str] = result.get("insights", [])
    if insights:
        lines.append("## Key Insights")
        for insight in insights:
            lines.append(f"- {insight}")
        lines.append("")

    data = result.get("data")
    feature = result.get("feature", "")

    # ── Per-feature data formatting ──────────────────────────────────────────
    if feature == "low_stock" and isinstance(data, list) and data:
        lines.append("## Products Needing Attention")
        for item in data[:10]:
            status_icon = "🔴" if item["status"] == "out_of_stock" else "🟠" if item["status"] == "critical" else "🟡"
            lines.append(
                f"{status_icon} **{item['name']}** — {item['current_stock']} units ({item['status'].replace('_', ' ')})"
            )
        if len(data) > 10:
            lines.append(f"…and {len(data) - 10} more.")

    elif feature == "expiry_summary" and isinstance(data, dict):
        urgent = data.get("urgent_products", [])
        if urgent:
            lines.append("## Urgent Products")
            for u in urgent[:8]:
                days = u.get("days_remaining", 0)
                tag = "EXPIRED" if u["alert_type"] == "expired" else f"{days}d left"
                lines.append(f"- **{u['product_name']}** — {tag} (expires {u['expiry_date']})")

    elif feature == "dead_stock" and isinstance(data, list) and data:
        lines.append("## Dead Stock Products")
        for item in data[:8]:
            lines.append(
                f"- **{item['product_name']}** — inactive {item['days_inactive']} days, "
                f"{item['current_stock']} units on hand"
            )

    elif feature == "reorder_suggestions" and isinstance(data, list) and data:
        lines.append("## Reorder List")
        for item in data[:10]:
            lines.append(
                f"- **{item['name']}** — reorder **{item['suggested_reorder_qty']} units** "
                f"(current: {item['current_stock']}, priority: {item['priority'].replace('_', ' ')})"
            )

    elif feature == "inventory_summary" and isinstance(data, dict):
        lines.append("## Stock Breakdown")
        lines.append(f"- Healthy: **{data.get('healthy_products', 0)}** products")
        lines.append(f"- Low stock: **{data.get('low_stock_products', 0)}** products")
        lines.append(f"- Critical: **{data.get('critical_products', 0)}** products")
        lines.append(f"- Out of stock: **{data.get('out_of_stock_products', 0)}** products")

    elif feature == "dashboard_insights" and isinstance(data, dict):
        stats = data.get("stats", {})
        if stats:
            lines.append("## Dashboard Stats")
            lines.append(f"- Total products: **{stats.get('total_products', 0)}**")
            lines.append(f"- Total stock units: **{stats.get('total_stock_units', 0)}**")
            lines.append(f"- Expired batches: **{stats.get('expired_products', 0)}**")
            lines.append(f"- Dead stock items: **{stats.get('dead_stock', 0)}**")

    elif feature == "shelf_health" and isinstance(data, dict):
        score  = data.get("health_score", 0)
        status = data.get("status", "")
        lines.append(f"## Shelf Health: {score}/100 — {status}")
        deductions = data.get("deductions", {})
        if any(deductions.values()):
            lines.append("**Deductions:**")
            if deductions.get("expired"):
                lines.append(f"- Expired items: −{deductions['expired']} pts")
            if deductions.get("dead_stock"):
                lines.append(f"- Dead stock: −{deductions['dead_stock']} pts")
            if deductions.get("low_stock"):
                lines.append(f"- Low stock: −{deductions['low_stock']} pts")

    elif feature == "product_lookup" and data:
        lines.append(f"## Product: {data.get('name')}")
        lines.append(f"- Stock: **{data.get('current_stock')} {data.get('unit_type', 'pcs')}**")
        if data.get("brand"):
            lines.append(f"- Brand: {data['brand']}")
        if data.get("category"):
            lines.append(f"- Category: {data['category']}")
        if data.get("barcode"):
            lines.append(f"- Barcode: `{data['barcode']}`")
        exp = data.get("expiry_info")
        if exp:
            lines.append(
                f"- Expiry: **{exp['expiry_date']}** ({exp['days_remaining']} days — {exp['status']})"
            )

    elif feature == "fast_moving" and isinstance(data, list) and data:
        lines.append("## Top Fast-Moving Products")
        for item in data[:8]:
            lines.append(
                f"{item['rank']}. **{item['name']}** — score {item['activity_score']} "
                f"({item['detection_count']} detections, {item['scan_count']} scans)"
            )

    elif feature == "help":
        commands = data.get("commands", []) if isinstance(data, dict) else []
        if commands:
            lines.append("## Available Commands")
            for cmd in commands:
                lines.append(f"- {cmd}")

    return "\n".join(lines).strip()


async def chat(
    db: AsyncSession,
    messages: List[Dict[str, str]],
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Main chat handler.

    Accepts the full conversation history from the frontend
    ([{role, content}, ...]) and routes the last user message through
    intent detection → rule-based service → formatted reply.

    Returns:
        { "reply": str, "intent": str | None, "suggested_actions": [] }
    """
    # Extract the last user message
    user_messages = [m for m in messages if m.role == "user"]


    if not user_messages:
        reply = "I didn't receive a message. Please type a question about your inventory."
        return {"reply": reply, "intent": None, "suggested_actions": []}

    last_message = user_messages[-1].content.strip()

    # Persist to in-memory history
    _history.append({
        "role":      "user",
        "content":   last_message,
        "timestamp": _now_iso(),
    })

    # Detect intent
    b_intent, f_intent = _detect_intent(last_message)

    # Route to appropriate rule-based function
    result: Optional[Dict[str, Any]] = None

    if b_intent == "low_stock":
        result = await get_low_stock(db)
    elif b_intent == "expiry":
        result = await get_expiry_summary(db)
    elif b_intent == "dead_stock":
        result = await get_dead_stock_summary(db)
    elif b_intent == "reorder":
        result = await get_reorder_suggestions(db)
    elif b_intent == "summary":
        result = await get_inventory_summary(db)
    elif b_intent in ("insights", "run_analysis"):
        result = await get_dashboard_insights(db)
    elif b_intent == "shelf_health":
        result = await get_shelf_health(db)
    elif b_intent == "fast_moving":
        result = await get_fast_moving(db)
    elif b_intent == "invoices":
        # Surface context-level invoice info
        ctx = await get_context(db)
        pending = ctx.get("pending_invoices", 0)
        result = {
            "feature":  "invoices",
            "summary":  f"There are currently **{pending}** pending invoice(s) awaiting verification.",
            "data":     {"pending_invoices": pending},
            "insights": [
                f"{pending} invoice(s) are pending." if pending
                else "No pending invoices — all deliveries are verified."
            ],
        }
        f_intent = "view_invoices"
    else:
        # Fallback: try product lookup
        lookup = await product_lookup(db, last_message)
        if lookup.get("data") is not None:
            result   = lookup
            f_intent = "view_products"
        else:
            # Final help fallback
            result = {
                "feature": "help",
                "summary": "I didn't understand that. Here's what I can help with.",
                "data": {
                    "commands": [
                        "low stock / running out / restock",
                        "expiry / expired / expiring",
                        "dead stock / inactive / not moving",
                        "reorder / order more",
                        "summary / overview",
                        "insight / dashboard / full analysis",
                        "shelf health",
                        "fast moving / popular",
                        "invoice / pending invoices",
                        "<product name or barcode> — look up a product",
                    ]
                },
                "insights": ["Try asking: 'show low stock', 'expiry summary', or 'shelf health'."],
            }
            f_intent = None

    reply = _format_reply(result)

    # Persist assistant reply
    _history.append({
        "role":      "assistant",
        "content":   reply,
        "timestamp": _now_iso(),
    })

    # Trim history to last 200 messages to avoid unbounded growth
    if len(_history) > 200:
        del _history[:len(_history) - 200]

    return {
        "reply":             reply,
        "intent":            f_intent,
        "suggested_actions": [],   # populated client-side via buildSuggestedActions()
    }


async def run_action(
    db: AsyncSession,
    action: str,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Quick-action dispatcher.
    Maps action identifier strings to rule-based service calls and returns
    a { reply, intent, suggested_actions } envelope identical to /chat so
    the frontend can handle both responses the same way.
    """
    action = (action or "").lower().strip()
    payload = payload or {}

    action_map: Dict[str, Any] = {
        "get_summary":        (get_inventory_summary,  "view_products"),
        "inventory_summary":  (get_inventory_summary,  "view_products"),
        "get_low_stock":      (get_low_stock,          "view_products"),
        "low_stock":          (get_low_stock,          "view_products"),
        "get_expiry":         (get_expiry_summary,     "view_expiry"),
        "expiry_summary":     (get_expiry_summary,     "view_expiry"),
        "expiry":             (get_expiry_summary,     "view_expiry"),
        "get_dead_stock":     (get_dead_stock_summary, "view_dead_stock"),
        "dead_stock":         (get_dead_stock_summary, "view_dead_stock"),
        "get_reorder":        (get_reorder_suggestions, "view_products"),
        "reorder":            (get_reorder_suggestions, "view_products"),
        "get_insights":       (get_dashboard_insights, "run_analysis"),
        "dashboard_insights": (get_dashboard_insights, "run_analysis"),
        "run_analysis":       (get_dashboard_insights, "run_analysis"),
        "get_shelf_health":   (get_shelf_health,       "view_reports"),
        "shelf_health":       (get_shelf_health,       "view_reports"),
        "get_fast_moving":    (get_fast_moving,        "view_products"),
        "fast_moving":        (get_fast_moving,        "view_products"),
    }

    entry = action_map.get(action)

    if entry is None:
        return {
            "reply":             f"Unknown action `{action}`. Supported actions: {', '.join(action_map.keys())}.",
            "intent":            None,
            "suggested_actions": [],
        }

    fn, f_intent = entry
    result = await fn(db)
    reply  = _format_reply(result)

    return {
        "reply":             reply,
        "intent":            f_intent,
        "suggested_actions": [],
    }


# ══════════════════════════════════════════════════════════════════════════════
# EXISTING RULE-BASED HELPERS (unchanged)
# ══════════════════════════════════════════════════════════════════════════════

async def get_inventory_summary(db: AsyncSession) -> Dict[str, Any]:
    result = await db.execute(select(Product))
    products: List[Product] = result.scalars().all()

    total_products = len(products)
    total_stock    = sum(p.current_stock for p in products)
    out_of_stock   = [p for p in products if p.current_stock == 0]
    critical       = [p for p in products if 0 < p.current_stock <= CRITICAL_STOCK_THRESHOLD]
    low_stock      = [p for p in products if CRITICAL_STOCK_THRESHOLD < p.current_stock <= LOW_STOCK_THRESHOLD]
    healthy        = [p for p in products if p.current_stock > LOW_STOCK_THRESHOLD]

    data = {
        "total_products":        total_products,
        "total_stock":           total_stock,
        "healthy_products":      len(healthy),
        "low_stock_products":    len(low_stock),
        "critical_products":     len(critical),
        "out_of_stock_products": len(out_of_stock),
    }

    insights: List[str] = []
    if total_products == 0:
        insights.append("No products found in the system.")
    else:
        if out_of_stock:
            insights.append(f"{len(out_of_stock)} product(s) are completely out of stock.")
        if critical:
            insights.append(
                f"{len(critical)} product(s) are at critical stock levels "
                f"(<= {CRITICAL_STOCK_THRESHOLD} units)."
            )
        if low_stock:
            insights.append(
                f"{len(low_stock)} product(s) are running low "
                f"(<= {LOW_STOCK_THRESHOLD} units)."
            )
        if not out_of_stock and not critical and not low_stock:
            insights.append("All products are at healthy stock levels.")

    return {
        "feature": "inventory_summary",
        "summary": (
            f"Inventory has {total_products} products with {total_stock} total units. "
            f"{len(healthy)} healthy, {len(low_stock)} low, {len(critical)} critical, "
            f"{len(out_of_stock)} out of stock."
        ),
        "data":         data,
        "insights":     insights,
        "generated_at": _now_iso(),
    }


async def get_low_stock(db: AsyncSession) -> Dict[str, Any]:
    result = await db.execute(
        select(Product)
        .where(Product.current_stock <= LOW_STOCK_THRESHOLD)
        .order_by(Product.current_stock.asc())
    )
    products: List[Product] = result.scalars().all()

    data = [
        {
            "id":            p.id,
            "name":          p.name,
            "barcode":       p.barcode,
            "brand":         p.brand,
            "category":      p.category,
            "current_stock": p.current_stock,
            "status": (
                "out_of_stock" if p.current_stock == 0
                else "critical" if p.current_stock <= CRITICAL_STOCK_THRESHOLD
                else "low"
            ),
        }
        for p in products
    ]

    out_count  = sum(1 for p in products if p.current_stock == 0)
    crit_count = sum(1 for p in products if 0 < p.current_stock <= CRITICAL_STOCK_THRESHOLD)

    insights: List[str] = []
    if out_count:
        insights.append(f"{out_count} product(s) are out of stock — immediate restocking required.")
    if crit_count:
        insights.append(f"{crit_count} product(s) are at critical levels — reorder soon.")
    if not products:
        insights.append("All products are above the low stock threshold. No action needed.")

    return {
        "feature": "low_stock",
        "summary": (
            f"{len(products)} product(s) are at or below the low stock "
            f"threshold of {LOW_STOCK_THRESHOLD} units."
        ),
        "data":         data,
        "insights":     insights,
        "generated_at": _now_iso(),
    }


async def get_expiry_summary(db: AsyncSession) -> Dict[str, Any]:
    result = await db.execute(
        select(ExpiryAlert).where(ExpiryAlert.is_resolved.is_(False))
    )
    alerts: List[ExpiryAlert] = result.scalars().all()

    expired       = [a for a in alerts if a.alert_type == "expired"]
    expiring_soon = [a for a in alerts if a.alert_type == "expiring_soon"]
    active        = [a for a in alerts if a.alert_type == "active"]

    urgent = sorted(
        expired + expiring_soon,
        key=lambda a: (a.alert_type != "expired", a.days_remaining if a.days_remaining is not None else 0),
    )[:10]

    urgent_data = [
        {
            "product_name":   a.product_name,
            "expiry_date":    a.expiry_date.isoformat(),
            "days_remaining": a.days_remaining,
            "alert_type":     a.alert_type,
        }
        for a in urgent
    ]

    insights: List[str] = []
    if expired:
        insights.append(
            f"URGENT: {len(expired)} product(s) have already expired and "
            f"must be removed immediately."
        )
    if expiring_soon:
        insights.append(
            f"{len(expiring_soon)} product(s) are expiring soon — review and act quickly."
        )
    if not expired and not expiring_soon:
        insights.append("No expiry issues detected. All tracked products are within safe dates.")

    return {
        "feature": "expiry_summary",
        "summary": (
            f"{len(expired)} expired, {len(expiring_soon)} expiring soon, "
            f"{len(active)} active across {len(alerts)} unresolved alerts."
        ),
        "data": {
            "expired_count":       len(expired),
            "expiring_soon_count": len(expiring_soon),
            "active_count":        len(active),
            "urgent_products":     urgent_data,
        },
        "insights":     insights,
        "generated_at": _now_iso(),
    }


async def get_dead_stock_summary(db: AsyncSession) -> Dict[str, Any]:
    result = await db.execute(
        select(DeadStock, Product)
        .join(Product, DeadStock.product_id == Product.id)
        .where(DeadStock.is_dead_stock.is_(True))
        .order_by(DeadStock.days_inactive.desc())
    )
    rows = result.all()

    data = [
        {
            "product_id":    ds.product_id,
            "product_name":  p.name,
            "days_inactive": ds.days_inactive,
            "last_movement": ds.last_movement.isoformat() if ds.last_movement else None,
            "flagged_at":    ds.flagged_at.isoformat()    if ds.flagged_at    else None,
            "current_stock": p.current_stock,
        }
        for ds, p in rows
    ]

    insights: List[str] = []
    if data:
        insights.append(f"{len(data)} product(s) flagged as dead stock.")
        longest = max(data, key=lambda x: x["days_inactive"])
        insights.append(
            f"'{longest['product_name']}' has been inactive for "
            f"{longest['days_inactive']} days."
        )
        total_tied = sum(d["current_stock"] for d in data)
        if total_tied > 0:
            insights.append(
                f"{total_tied} units of stock are tied up in dead stock products."
            )
    else:
        insights.append("No dead stock detected. All products show recent activity.")

    return {
        "feature":      "dead_stock",
        "summary":      f"{len(data)} product(s) classified as dead stock.",
        "data":         data,
        "insights":     insights,
        "generated_at": _now_iso(),
    }


async def get_reorder_suggestions(db: AsyncSession) -> Dict[str, Any]:
    ds_result = await db.execute(
        select(DeadStock.product_id).where(DeadStock.is_dead_stock.is_(True))
    )
    dead_stock_ids: set = set(ds_result.scalars().all())

    result = await db.execute(
        select(Product)
        .where(Product.current_stock <= LOW_STOCK_THRESHOLD)
        .order_by(Product.current_stock.asc())
    )
    products: List[Product] = result.scalars().all()

    eligible = [p for p in products if p.id not in dead_stock_ids]

    def _priority(p: Product) -> int:
        if p.current_stock == 0:
            return 1
        if p.current_stock <= CRITICAL_STOCK_THRESHOLD:
            return 2
        return 3

    eligible.sort(key=_priority)

    data = [
        {
            "id":                    p.id,
            "name":                  p.name,
            "barcode":               p.barcode,
            "brand":                 p.brand,
            "category":              p.category,
            "current_stock":         p.current_stock,
            "priority": (
                "out_of_stock" if p.current_stock == 0
                else "critical" if p.current_stock <= CRITICAL_STOCK_THRESHOLD
                else "low"
            ),
            "suggested_reorder_qty": max(50 - p.current_stock, 10),
        }
        for p in eligible
    ]

    insights: List[str] = []
    if data:
        high_priority = [d for d in data if d["priority"] in ("out_of_stock", "critical")]
        if high_priority:
            insights.append(
                f"{len(high_priority)} product(s) need immediate reordering "
                f"(out of stock or critical)."
            )
        insights.append(
            f"{len(dead_stock_ids)} dead stock product(s) excluded from reorder list."
        )
    else:
        insights.append("No reorder actions required at this time.")

    return {
        "feature":      "reorder_suggestions",
        "summary":      f"{len(data)} product(s) suggested for reorder.",
        "data":         data,
        "insights":     insights,
        "generated_at": _now_iso(),
    }


async def product_lookup(db: AsyncSession, query: str) -> Dict[str, Any]:
    q = query.strip()
    product: Optional[Product] = None

    r = await db.execute(select(Product).where(Product.barcode == q))
    product = r.scalar_one_or_none()

    if not product:
        r = await db.execute(select(Product).where(Product.name.ilike(q)))
        product = r.scalar_one_or_none()

    if not product:
        r = await db.execute(
            select(Product).where(Product.name.ilike(f"%{q}%")).limit(1)
        )
        product = r.scalar_one_or_none()

    if not product:
        return {
            "feature":      "product_lookup",
            "summary":      f"No product found matching '{q}'.",
            "data":         None,
            "insights":     [f"No product matched barcode or name '{q}'."],
            "generated_at": _now_iso(),
        }

    br_result = await db.execute(
        select(BarcodeRecord)
        .where(BarcodeRecord.product_id == product.id)
        .order_by(BarcodeRecord.scanned_at.desc())
        .limit(1)
    )
    latest_br = br_result.scalar_one_or_none()

    expiry_info: Optional[Dict[str, Any]] = None
    if latest_br and latest_br.expiry_date:
        today    = date.today()
        days_left = (latest_br.expiry_date - today).days
        expiry_info = {
            "expiry_date":    latest_br.expiry_date.isoformat(),
            "days_remaining": days_left,
            "status": (
                "expired"        if days_left <= 0
                else "expiring_soon" if days_left <= 30
                else "ok"
            ),
        }

    data = {
        "id":             product.id,
        "name":           product.name,
        "barcode":        product.barcode,
        "brand":          product.brand,
        "category":       product.category,
        "weight":         product.weight,
        "unit_type":      product.unit_type,
        "current_stock":  product.current_stock,
        "last_sold_date": product.last_sold_date.isoformat() if product.last_sold_date else None,
        "expiry_info":    expiry_info,
    }

    stock_status = (
        "out_of_stock" if product.current_stock == 0
        else "critical" if product.current_stock <= CRITICAL_STOCK_THRESHOLD
        else "low"      if product.current_stock <= LOW_STOCK_THRESHOLD
        else "healthy"
    )

    insights = [f"Stock status: {stock_status} ({product.current_stock} units)."]
    if expiry_info:
        if expiry_info["status"] == "expired":
            insights.append("WARNING: Latest tracked batch has expired.")
        elif expiry_info["status"] == "expiring_soon":
            insights.append(
                f"Expiring in {expiry_info['days_remaining']} days — act soon."
            )

    return {
        "feature":      "product_lookup",
        "summary":      f"Found product: {product.name}",
        "data":         data,
        "insights":     insights,
        "generated_at": _now_iso(),
    }


async def get_dashboard_insights(db: AsyncSession) -> Dict[str, Any]:
    total_products = (await db.execute(select(func.count(Product.id)))).scalar() or 0
    total_stock    = (await db.execute(select(func.sum(Product.current_stock)))).scalar() or 0

    out_of_stock = (
        await db.execute(select(func.count(Product.id)).where(Product.current_stock == 0))
    ).scalar() or 0

    critical_count = (
        await db.execute(
            select(func.count(Product.id)).where(
                Product.current_stock > 0,
                Product.current_stock <= CRITICAL_STOCK_THRESHOLD,
            )
        )
    ).scalar() or 0

    low_count = (
        await db.execute(
            select(func.count(Product.id)).where(
                Product.current_stock > CRITICAL_STOCK_THRESHOLD,
                Product.current_stock <= LOW_STOCK_THRESHOLD,
            )
        )
    ).scalar() or 0

    expired_count = (
        await db.execute(
            select(func.count(ExpiryAlert.id)).where(
                ExpiryAlert.alert_type == "expired",
                ExpiryAlert.is_resolved.is_(False),
            )
        )
    ).scalar() or 0

    expiring_soon_count = (
        await db.execute(
            select(func.count(ExpiryAlert.id)).where(
                ExpiryAlert.alert_type == "expiring_soon",
                ExpiryAlert.is_resolved.is_(False),
            )
        )
    ).scalar() or 0

    dead_stock_count = (
        await db.execute(
            select(func.count(DeadStock.id)).where(DeadStock.is_dead_stock.is_(True))
        )
    ).scalar() or 0

    stats = {
        "total_products":    total_products,
        "total_stock_units": int(total_stock),
        "out_of_stock":      out_of_stock,
        "critical_stock":    critical_count,
        "low_stock":         low_count,
        "expired_products":  expired_count,
        "expiring_soon":     expiring_soon_count,
        "dead_stock":        dead_stock_count,
    }

    insights: List[str] = []
    if expired_count > 0:
        insights.append(
            f"URGENT: {expired_count} expired product batch(es) detected — "
            f"remove from shelves immediately."
        )
    if expiring_soon_count > 0:
        insights.append(
            f"WARNING: {expiring_soon_count} product batch(es) expiring soon — "
            f"prioritise sales or markdowns."
        )
    if out_of_stock > 0:
        insights.append(f"{out_of_stock} product(s) are out of stock — reorder required.")
    if critical_count > 0:
        insights.append(
            f"{critical_count} product(s) at critical stock levels "
            f"(<= {CRITICAL_STOCK_THRESHOLD} units)."
        )
    if low_count > 0:
        insights.append(f"{low_count} product(s) are running low (<= {LOW_STOCK_THRESHOLD} units).")
    if total_products > 0:
        dead_ratio = dead_stock_count / total_products
        if dead_ratio > 0.3:
            insights.append(
                f"High dead stock ratio: {dead_stock_count}/{total_products} products "
                f"({dead_ratio * 100:.0f}%) show no recent activity."
            )
        elif dead_stock_count > 0:
            insights.append(f"{dead_stock_count} product(s) flagged as dead stock.")
    if not insights:
        insights.append("Inventory is in good health. No critical issues detected.")

    return {
        "feature":  "dashboard_insights",
        "summary":  f"Inventory health check: {len(insights)} insight(s) generated.",
        "data":     {"stats": stats, "insights": insights},
        "insights": insights,
        "generated_at": _now_iso(),
    }


async def get_fast_moving(db: AsyncSession) -> Dict[str, Any]:
    detection_count_col = func.count(Detection.id).label("detection_count")

    det_result = await db.execute(
        select(Detection.product_id, detection_count_col)
        .where(Detection.product_id.isnot(None))
        .group_by(Detection.product_id)
        .order_by(desc(detection_count_col))
        .limit(20)
    )
    detection_rows = det_result.all()

    scan_result = await db.execute(
        select(BarcodeRecord.product_id, func.count(BarcodeRecord.id).label("scan_count"))
        .where(BarcodeRecord.product_id.isnot(None))
        .group_by(BarcodeRecord.product_id)
    )
    scan_rows: Dict[int, int] = {
        row.product_id: row.scan_count
        for row in scan_result.all()
        if row.product_id is not None
    }

    score_map: Dict[int, Dict[str, Any]] = {}

    for row in detection_rows:
        pid = row.product_id
        if pid is None:
            continue
        scans = scan_rows.get(pid, 0)
        score_map[pid] = {
            "product_id":      pid,
            "detection_count": row.detection_count,
            "scan_count":      scans,
            "activity_score":  row.detection_count + scans * 2,
        }

    for pid, scans in scan_rows.items():
        if pid is None or pid in score_map:
            continue
        score_map[pid] = {
            "product_id":      pid,
            "detection_count": 0,
            "scan_count":      scans,
            "activity_score":  scans * 2,
        }

    ranked = sorted(score_map.values(), key=lambda x: x["activity_score"], reverse=True)[:10]

    data: List[Dict[str, Any]] = []
    if ranked:
        product_ids = [r["product_id"] for r in ranked]
        p_result = await db.execute(
            select(Product).where(Product.id.in_(product_ids))
        )
        products_map: Dict[int, Product] = {
            p.id: p for p in p_result.scalars().all()
        }
        for rank_idx, r in enumerate(ranked, start=1):
            p = products_map.get(r["product_id"])
            data.append({
                "rank":            rank_idx,
                "product_id":      r["product_id"],
                "name":            p.name          if p else "Unknown",
                "category":        p.category      if p else None,
                "current_stock":   p.current_stock if p else None,
                "detection_count": r["detection_count"],
                "scan_count":      r["scan_count"],
                "activity_score":  r["activity_score"],
            })

    insights: List[str] = []
    if data:
        insights.append(
            f"Top mover: '{data[0]['name']}' with activity score {data[0]['activity_score']}."
        )
    else:
        insights.append(
            "No activity data available yet. "
            "Scan products or run detections to track movement."
        )

    return {
        "feature":      "fast_moving",
        "summary":      f"Top {len(data)} fast-moving product(s) ranked by detection and scan activity.",
        "data":         data,
        "insights":     insights,
        "generated_at": _now_iso(),
    }


async def get_shelf_health(db: AsyncSession) -> Dict[str, Any]:
    expired_count = (
        await db.execute(
            select(func.count(ExpiryAlert.id)).where(
                ExpiryAlert.alert_type == "expired",
                ExpiryAlert.is_resolved.is_(False),
            )
        )
    ).scalar() or 0

    dead_stock_count = (
        await db.execute(
            select(func.count(DeadStock.id)).where(DeadStock.is_dead_stock.is_(True))
        )
    ).scalar() or 0

    low_stock_count = (
        await db.execute(
            select(func.count(Product.id)).where(
                Product.current_stock > 0,
                Product.current_stock <= LOW_STOCK_THRESHOLD,
            )
        )
    ).scalar() or 0

    score = 100
    score -= expired_count    * 10
    score -= dead_stock_count * 5
    score -= low_stock_count  * 2
    score  = max(score, 0)

    if score >= 90:
        status = "Excellent"
    elif score >= 75:
        status = "Good"
    elif score >= 50:
        status = "Average"
    else:
        status = "Critical"

    data = {
        "health_score":  score,
        "expired_items": expired_count,
        "dead_stock":    dead_stock_count,
        "low_stock":     low_stock_count,
        "status":        status,
        "deductions": {
            "expired":    expired_count    * 10,
            "dead_stock": dead_stock_count * 5,
            "low_stock":  low_stock_count  * 2,
        },
    }

    insights = [f"Shelf health is {status} with a score of {score}/100."]
    if expired_count:
        insights.append(f"Expired items deducted {expired_count * 10} points.")
    if dead_stock_count:
        insights.append(f"Dead stock deducted {dead_stock_count * 5} points.")
    if low_stock_count:
        insights.append(f"Low stock items deducted {low_stock_count * 2} points.")

    return {
        "feature":      "shelf_health",
        "summary":      f"Shelf health score: {score}/100 — {status}.",
        "data":         data,
        "insights":     insights,
        "generated_at": _now_iso(),
    }


# ── Legacy chat handler kept for backward compatibility with old copilot routes
async def handle_chat(db: AsyncSession, message: str) -> Dict[str, Any]:
    """Legacy single-message intent router (used by old GET /copilot/* endpoints)."""
    b_intent, _ = _detect_intent(message)

    if b_intent == "low_stock":   return await get_low_stock(db)
    if b_intent == "expiry":      return await get_expiry_summary(db)
    if b_intent == "dead_stock":  return await get_dead_stock_summary(db)
    if b_intent == "reorder":     return await get_reorder_suggestions(db)
    if b_intent == "summary":     return await get_inventory_summary(db)
    if b_intent in ("insights",): return await get_dashboard_insights(db)
    if b_intent == "shelf_health":return await get_shelf_health(db)
    if b_intent == "fast_moving": return await get_fast_moving(db)

    lookup = await product_lookup(db, message)
    if lookup["data"] is not None:
        return lookup

    return {
        "feature": "help",
        "summary": "I didn't understand that. Here's what I can help with.",
        "data": {
            "commands": [
                "low stock / running out / restock",
                "expiry / expired / expiring",
                "dead stock / inactive / not moving",
                "reorder / order more",
                "summary / overview",
                "insight / dashboard / status",
                "health",
                "fast moving / popular",
                "<product name or barcode> — look up a specific product",
            ]
        },
        "insights":     ["Try asking: 'show low stock', 'expiry summary', or 'shelf health'."],
        "generated_at": _now_iso(),
    }
