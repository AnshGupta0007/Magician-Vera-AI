import re
import hashlib
from typing import Optional


AUTO_REPLY_PATTERNS = [
    "thank you for contacting",
    "our team will respond",
    "automated response",
    "automated assistant",
    "auto-reply",
    "auto reply",
    "i am an automated",
    "this is an automated",
    "will get back to you",
    "we will respond shortly",
    "cannot reply to this message",
    "main ek automated",
    "yeh ek automated",
    "madad ke liye shukriya",
    "team tak pahuncha",
    "team tak pahuncha deti",
    "automated hai",
    "out of office",
    "currently unavailable",
    "i'll get back to you",
]

YES_PATTERNS = [
    r"\byes\b", r"\bok\b", r"\bsure\b", r"\bgo ahead\b", r"\bproceed\b",
    r"\blet'?s do it\b", r"\bsounds good\b", r"\bplease do\b", r"\bconfirm\b",
    r"\bdo it\b", r"\bsend me\b", r"\bhaan\b", r"\bha\b", r"\bbilkul\b",
    r"\bchalega\b", r"\bthik hai\b", r"\btheek hai\b", r"\balright\b",
    r"\bwhats next\b", r"\bwhat'?s next\b", r"\bnext step\b",
]

NO_PATTERNS = [
    r"\bno\b", r"\bnot now\b", r"\bnot interested\b", r"\bstop\b",
    r"\bdon'?t\b", r"\bnahi\b", r"\bna\b", r"\bmat bhejna\b",
    r"\bbusy\b", r"\blater\b", r"\bmaybe later\b", r"\bno thanks\b",
    r"\bno thank you\b", r"\bneed to think\b", r"\bwill let you know\b",
]

ABUSE_PATTERNS = [
    r"\bspam\b", r"\buseless\b", r"\bannoy\b", r"\bwaste\b",
    r"\bbakwas\b", r"\bband karo\b", r"\bbandh karo\b",
    r"\bstop messaging\b", r"\bblock\b", r"\bfake\b",
    r"\bscam\b", r"\bfraud\b",
]

QUESTION_INDICATORS = [
    "?", "what", "how", "when", "why", "which", "where", "who",
    "kya", "kaise", "kab", "kyun", "kaun", "kahan",
    "can you", "could you", "would you", "is it", "are you",
    "tell me", "explain", "clarify",
]


def detect_auto_reply(message: str) -> bool:
    lower = message.lower().strip()
    for pattern in AUTO_REPLY_PATTERNS:
        if pattern in lower:
            return True
    return False


def detect_intent(message: str, auto_reply_count: int = 0, merchant_messages: list[str] = None) -> str:
    lower = message.lower().strip()

    # Content-based auto-reply check (highest priority)
    if detect_auto_reply(message):
        return "auto_reply"

    # Abuse check (before YES/NO so "stop spamming" → abuse not no)
    for pattern in ABUSE_PATTERNS:
        if re.search(pattern, lower):
            return "abuse"

    # YES check before repetition check so "Ok lets do it" repeated → still "yes"
    for pattern in YES_PATTERNS:
        if re.search(pattern, lower):
            return "yes"

    # NO check (after YES to avoid "not now" shadowing)
    for pattern in NO_PATTERNS:
        if re.search(pattern, lower):
            return "no"

    # Repeated-message auto-reply (only for genuinely ambiguous messages)
    if merchant_messages and len(merchant_messages) >= 2:
        if merchant_messages[-1] == message and merchant_messages[-2] == message:
            return "auto_reply"

    # Question check
    for indicator in QUESTION_INDICATORS:
        if indicator in lower:
            return "question"

    return "general"


def fmt_ctr(ctr: float) -> str:
    return f"{ctr * 100:.1f}%"


def estimate_missed_leads(views: int, merchant_ctr: float, peer_ctr: float) -> int:
    if peer_ctr <= merchant_ctr:
        return 0
    return max(0, round(views * (peer_ctr - merchant_ctr)))


def months_since(date_str: str) -> int:
    if not date_str:
        return 0
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        now = datetime(2026, 4, 29)
        delta = now - dt.replace(tzinfo=None)
        return max(0, round(delta.days / 30))
    except Exception:
        return 6


def get_active_offers(merchant: dict) -> list[dict]:
    return [o for o in merchant.get("offers", []) if o.get("status") == "active"]


def primary_language(merchant: dict) -> str:
    langs = merchant.get("identity", {}).get("languages", ["en"])
    if "hi" in langs or "hi-en" in str(langs).lower():
        return "hi_en"
    return "en"


def merchant_name(merchant: dict) -> str:
    return merchant.get("identity", {}).get("name", "").strip()


def owner_name(merchant: dict) -> str:
    return merchant.get("identity", {}).get("owner_first_name", "").strip()


def locality(merchant: dict) -> str:
    return merchant.get("identity", {}).get("locality", "").strip()


def make_conv_id(merchant_id: str, trigger_id: str) -> str:
    raw = f"{merchant_id}:{trigger_id}"
    h = hashlib.md5(raw.encode()).hexdigest()[:8]
    return f"conv_{merchant_id}_{h}"


def safe_get(d: dict, *keys, default=None):
    for key in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(key, default)
        if d is None:
            return default
    return d
