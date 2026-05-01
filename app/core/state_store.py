import threading
from datetime import datetime
from typing import Optional
from app.core.models import ConversationState

VALID_SCOPES = {"category", "merchant", "customer", "trigger"}


class StateStore:
    def __init__(self):
        self._lock = threading.RLock()
        self._store: dict[str, dict[str, dict]] = {
            "category": {},
            "merchant": {},
            "customer": {},
            "trigger": {},
        }
        self._conversations: dict[str, ConversationState] = {}
        self._sent_suppression: set[str] = set()

    # ── Context store ──────────────────────────────────────────────────────────

    def put(self, scope: str, context_id: str, version: int, payload: dict) -> dict:
        if scope not in VALID_SCOPES:
            return {"accepted": False, "reason": "invalid_scope"}
        with self._lock:
            existing = self._store[scope].get(context_id)
            if existing and existing["version"] > version:
                return {
                    "accepted": False,
                    "reason": "stale_version",
                    "current_version": existing["version"],
                }
            self._store[scope][context_id] = {"version": version, "payload": payload}
            return {
                "accepted": True,
                "ack_id": f"ack_{context_id}_v{version}",
                "stored_at": datetime.utcnow().isoformat() + "Z",
            }

    def get(self, scope: str, context_id: str) -> Optional[dict]:
        with self._lock:
            entry = self._store.get(scope, {}).get(context_id)
            return entry["payload"] if entry else None

    def counts(self) -> dict:
        with self._lock:
            return {s: len(v) for s, v in self._store.items()}

    def all_of_scope(self, scope: str) -> dict:
        with self._lock:
            return {k: v["payload"] for k, v in self._store.get(scope, {}).items()}

    # ── Conversation state ─────────────────────────────────────────────────────

    def get_conversation(self, conv_id: str) -> Optional[ConversationState]:
        with self._lock:
            return self._conversations.get(conv_id)

    def save_conversation(self, state: ConversationState):
        with self._lock:
            self._conversations[state.conversation_id] = state

    # ── Suppression ────────────────────────────────────────────────────────────

    def is_suppressed(self, suppression_key: str) -> bool:
        with self._lock:
            return suppression_key in self._sent_suppression

    def suppress(self, suppression_key: str):
        with self._lock:
            self._sent_suppression.add(suppression_key)

    def active_conversations_for_merchant(self, merchant_id: str) -> list[str]:
        with self._lock:
            return [
                cid
                for cid, s in self._conversations.items()
                if s.merchant_id == merchant_id and s.status == "active"
            ]


store = StateStore()
