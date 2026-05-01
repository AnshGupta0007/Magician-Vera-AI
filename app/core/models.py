from pydantic import BaseModel
from typing import Any, Optional


class ContextRequest(BaseModel):
    scope: str
    context_id: str
    version: int
    payload: dict[str, Any]
    delivered_at: str


class TickRequest(BaseModel):
    now: str
    available_triggers: list[str] = []


class ReplyRequest(BaseModel):
    conversation_id: str
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    from_role: str = "merchant"
    message: str
    received_at: str
    turn_number: int


class ConversationState(BaseModel):
    conversation_id: str
    merchant_id: str
    customer_id: Optional[str] = None
    trigger_id: str
    trigger_kind: str
    last_bot_body: str
    turn_number: int = 1
    status: str = "active"
    sent_bodies: list[str] = []
    merchant_messages: list[str] = []
    auto_reply_count: int = 0
    intent_history: list[str] = []
