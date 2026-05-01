"""
Processes a batch of trigger IDs from a tick request.
Returns a list of action dicts ready to return from /v1/tick.
"""
import asyncio
from typing import Optional
from app.core.state_store import store
from app.core.composer import compose
from app.core.utils import make_conv_id
from app.core.models import ConversationState
from app import config


async def process_triggers(available_triggers: list[str], now: str) -> list[dict]:
    tasks = []
    for trg_id in available_triggers[:config.MAX_ACTIONS_PER_TICK]:
        tasks.append(_process_one(trg_id, now))

    results = await asyncio.gather(*tasks, return_exceptions=True)

    actions = []
    seen_conv_ids = set()
    for r in results:
        if isinstance(r, Exception) or r is None:
            continue
        conv_id = r.get("conversation_id", "")
        if conv_id in seen_conv_ids:
            continue
        seen_conv_ids.add(conv_id)
        actions.append(r)

    return actions


async def _process_one(trg_id: str, now: str) -> Optional[dict]:
    trigger = store.get("trigger", trg_id)
    if not trigger:
        return None

    # Skip expired triggers
    expires_at = trigger.get("expires_at", "")
    if expires_at and expires_at < now:
        return None

    # Suppression check
    suppression_key = trigger.get("suppression_key", "")
    if suppression_key and store.is_suppressed(suppression_key):
        return None

    merchant_id = trigger.get("merchant_id")
    customer_id = trigger.get("customer_id")

    if not merchant_id:
        return None

    merchant = store.get("merchant", merchant_id)
    if not merchant:
        return None

    cat_slug = merchant.get("category_slug", "")
    category = store.get("category", cat_slug) or {}

    customer = store.get("customer", customer_id) if customer_id else None

    # Compose the message
    try:
        msg = await compose(trigger, merchant, category, customer)
    except Exception:
        return None

    if not msg or not msg.get("body"):
        return None

    conv_id = make_conv_id(merchant_id, trg_id)

    # Save conversation state for reply handling
    conv_state = ConversationState(
        conversation_id=conv_id,
        merchant_id=merchant_id,
        customer_id=customer_id,
        trigger_id=trg_id,
        trigger_kind=trigger.get("kind", ""),
        last_bot_body=msg["body"],
        turn_number=1,
        status="active",
        sent_bodies=[msg["body"]],
    )
    store.save_conversation(conv_state)

    # Suppress to prevent duplicate sends in same tick
    if suppression_key:
        store.suppress(suppression_key)

    action = {
        "conversation_id": conv_id,
        "merchant_id": merchant_id,
        "customer_id": customer_id,
        "send_as": msg.get("send_as", "vera"),
        "trigger_id": trg_id,
        "template_name": f"vera_{trigger.get('kind', 'generic')}_v1",
        "template_params": _extract_template_params(msg, merchant),
        "body": msg["body"],
        "cta": msg.get("cta", "open_ended"),
        "suppression_key": msg.get("suppression_key", suppression_key),
        "rationale": msg.get("rationale", ""),
    }
    return action


def _extract_template_params(msg: dict, merchant: dict) -> list[str]:
    identity = merchant.get("identity", {})
    name = identity.get("name", "")
    locality = identity.get("locality", "")
    body_snippet = msg.get("body", "")[:50]
    return [name, locality, body_snippet]
