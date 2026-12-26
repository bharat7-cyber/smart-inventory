# ─────────────────────────────────────────────────────────────
# COPILOT
# ─────────────────────────────────────────────────────────────

class CopilotMessage(BaseModel):
    role: str
    content: str


class CopilotChatRequest(BaseModel):
    messages: List[CopilotMessage]
    context: Optional[Dict[str, Any]] = None


class CopilotChatResponse(BaseModel):
    reply: str
    intent: Optional[str] = None
    suggested_actions: List[Any] = Field(default_factory=list)


class CopilotActionRequest(BaseModel):
    action: str
    payload: Optional[Dict[str, Any]] = Field(default_factory=dict)


class CopilotContextResponse(BaseModel):
    total_products: int
    low_stock_count: int
    expiring_soon_count: int
    expired_count: int
    dead_stock_count: int
    pending_invoices: int
    generated_at: str