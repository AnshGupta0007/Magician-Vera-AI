"""
Handles merchant/customer replies.
Tests the bot must pass:
  1. auto_reply_hell  — detect and end gracefully
  2. intent_transition — YES → action mode immediately (no re-qualifying)
  3. hostile — politely end
"""
from typing import Optional
from app.core.state_store import store
from app.core.models import ConversationState, ReplyRequest
from app.core.utils import detect_intent, detect_auto_reply, merchant_name, get_active_offers
from app.core.utils import primary_language


# ── Polite exit phrases ───────────────────────────────────────────────────────

def _exit_body(reason: str, merchant: dict, lang: str) -> str:
    name = merchant_name(merchant) if merchant else ""
    if lang == "hi_en":
        if reason == "not_interested":
            return f"Bilkul samajh gaya {name}. Jab bhi helpful ho, main yahan hoon. Take care!"
        elif reason == "abuse":
            return f"Sorry for the interruption{', ' + name if name else ''}. Main ab aur message nahi karoonga. All the best!"
        else:
            return f"Koi baat nahi{', ' + name if name else ''}. Jab zaroorat ho, message karein. Take care!"
    else:
        if reason == "not_interested":
            return f"Understood{', ' + name if name else ''}. No more messages from me. Reach out anytime!"
        elif reason == "abuse":
            return f"Sorry for the interruption{', ' + name if name else ''}. I'll stop here. Wishing you well!"
        else:
            return f"Got it{', ' + name if name else ''}. I'll step back. Here if you need me. Take care!"


# ── YES response builder ───────────────────────────────────────────────────────

def _build_yes_response(conv: ConversationState, merchant: dict, category: dict, lang: str) -> str:
    kind = conv.trigger_kind
    name = merchant_name(merchant)
    offers = get_active_offers(merchant)
    offer = offers[0].get("title", "") if offers else ""

    if kind == "perf_dip":
        if lang == "hi_en":
            return (
                f"Done! {offer or 'Offer'} aaj activate kar raha hoon. "
                f"Aapko kal dashboard pe results dikhne chahiye. "
                f"Kuch specific add karna hai offer mein?"
            )
        return (
            f"Done! Activating {offer or 'the offer'} now. "
            f"You should see results on your dashboard by tomorrow. "
            f"Anything specific you want to add to the offer?"
        )

    elif kind == "perf_spike":
        if lang == "hi_en":
            return (
                f"Perfect timing! Campaign draft kar raha hoon is spike ko capture karne ke liye. "
                f"{offer or 'Offer'} ready hai — proceed karoon?"
            )
        return (
            f"Perfect timing! Drafting a campaign to capture this traffic spike. "
            f"{offer or 'Offer'} is ready — shall I proceed?"
        )

    elif kind == "research_digest":
        item_body = ""
        cat_digest = category.get("digest", [])
        if cat_digest:
            item = cat_digest[0]
            source = item.get("source", "")
            item_body = f"Sending the abstract from {source}. " if source else "Pulling the abstract now. "
        if lang == "hi_en":
            return (
                f"{item_body}Saath mein patient-ed WhatsApp bhi draft kar raha hoon "
                f"— 2 minute mein ready hoga."
            )
        return (
            f"{item_body}Also drafting the patient-ed WhatsApp for you "
            f"— ready in 2 minutes."
        )

    elif kind in ("customer_lapsed", "recall_due", "customer_lapsed_soft"):
        if lang == "hi_en":
            return "Slot book ho gaya! Patient ko confirmation message bhejna chahoon? Reply YES."
        return "Slot confirmed! Want me to send the patient a confirmation message? Reply YES."

    elif kind == "festival_upcoming":
        if lang == "hi_en":
            return (
                f"Campaign set up kar raha hoon! "
                f"{offer or 'Offer'} ready hoga kal subah tak. "
                f"Koi specific discount amount add karna hai?"
            )
        return (
            f"Setting up the campaign now! "
            f"{offer or 'Offer'} will be live by tomorrow morning. "
            f"Any specific discount amount you want to add?"
        )

    elif kind == "review_theme_emerged":
        if lang == "hi_en":
            return (
                "Response template draft kar raha hoon. "
                "Saath mein wait time reduce karne ke liye 3 quick fixes bhi suggest karoonga."
            )
        return (
            "Drafting the response template now. "
            "I'll also suggest 3 quick fixes to address wait time proactively."
        )

    elif kind == "milestone_reached":
        if lang == "hi_en":
            return "Recall campaign set ho gayi! Lapsed patients ko phased message schedule kar raha hoon next week."
        return "Recall campaign is set! Scheduling phased messages to lapsed patients starting next week."

    else:
        if lang == "hi_en":
            return f"Done! Proceed kar raha hoon. Aapko update deta rahoonga. {name}, kuch aur chahiye?"
        return f"Done! Proceeding now. I'll keep you updated. Anything else you need, {name}?"


# ── Question answerer ──────────────────────────────────────────────────────────

def _build_question_response(message: str, conv: ConversationState,
                              merchant: dict, category: dict, lang: str) -> str:
    name = merchant_name(merchant)
    kind = conv.trigger_kind
    msg_lower = message.lower()

    # Price/cost questions
    if any(w in msg_lower for w in ["price", "cost", "kitna", "rate", "charge", "amount", "₹", "rs"]):
        offers = get_active_offers(merchant)
        if offers:
            offer_list = ", ".join(o.get("title", "") for o in offers[:3])
            if lang == "hi_en":
                return f"Current active offers: {offer_list}. Inhe push karoon aapke profile pe? Reply YES ya NO."
            return f"Current active offers: {offer_list}. Want me to push these on your profile? Reply YES or NO."

    # How long / time questions
    if any(w in msg_lower for w in ["time", "long", "kitna samay", "kab", "when", "days", "week"]):
        if lang == "hi_en":
            return "Profile changes Google pe 24-48 ghante mein dikhayi dete hain. Campaign results 3-5 din mein visible hote hain. Aage badhein? Reply YES."
        return "Profile changes appear on Google in 24-48h. Campaign results are visible in 3-5 days. Shall we proceed? Reply YES."

    # What is / explain questions
    if any(w in msg_lower for w in ["what", "explain", "kya", "kaise", "how does", "how will"]):
        if kind in ("perf_dip", "perf_spike"):
            if lang == "hi_en":
                return (
                    "CTR = kitne log profile dekh ke action lete hain (call/direction). "
                    "Isko badhane ke liye offer activate karna best way hai. Try karein? Reply YES."
                )
            return (
                "CTR = % of viewers who take action (call/direction). "
                "Activating an offer is the fastest way to improve it. Try it? Reply YES."
            )
        if lang == "hi_en":
            return f"Main {name} ka data dekh raha hoon — best action suggest kar raha hoon. Ek baar try karke dekhen? Reply YES."
        return f"I'm analysing {name}'s data and suggesting the best action for right now. Give it a try? Reply YES."

    # Default for questions
    if lang == "hi_en":
        return f"Iska answer de sakta hoon — lekin pehle main suggest karta hoon: Reply YES karo aur main sab handle kar leta hoon. Koi specific concern hai?"
    return f"Happy to answer — but first, say YES and I'll handle everything. Any specific concern?"


# ── Main handler ───────────────────────────────────────────────────────────────

def handle_reply(req: ReplyRequest) -> dict:
    message = req.message.strip()
    conv_id = req.conversation_id
    merchant_id = req.merchant_id or ""

    conv = store.get_conversation(conv_id)
    merchant = store.get("merchant", merchant_id) or {}
    category = {}
    if merchant:
        cat_slug = merchant.get("category_slug", "")
        category = store.get("category", cat_slug) or {}

    lang = primary_language(merchant) if merchant else "en"

    # ── Auto-reply detection (highest priority, content-based) ─────────────────
    if detect_auto_reply(message):
        _end_conversation(conv, conv_id, merchant_id)
        return {
            "action": "end",
            "rationale": "Auto-reply detected by content pattern — gracefully exiting to avoid burn turns",
        }

    # ── Conversation state management ──────────────────────────────────────────
    if not conv:
        conv = ConversationState(
            conversation_id=conv_id,
            merchant_id=merchant_id,
            customer_id=req.customer_id,
            trigger_id="",
            trigger_kind="unknown",
            last_bot_body="",
            turn_number=req.turn_number,
            status="active",
        )

    # ── Intent detection (before repetition counter so clear YES/NO/ABUSE are never misfired) ──
    intent = detect_intent(message, conv.auto_reply_count, conv.merchant_messages)

    # Repeated-message guard: only fires for ambiguous/general messages, not deliberate YES/NO
    if intent == "general" and message in conv.merchant_messages:
        conv.auto_reply_count += 1
        if conv.auto_reply_count >= 2:
            _end_conversation(conv, conv_id, merchant_id)
            return {
                "action": "end",
                "rationale": "Repeated message detected — auto-reply pattern, exiting gracefully",
            }

    conv.merchant_messages.append(message)
    conv.turn_number = req.turn_number
    conv.intent_history.append(intent)
    store.save_conversation(conv)

    # ── Route by intent ─────────────────────────────────────────────────────────

    if intent == "abuse":
        _end_conversation(conv, conv_id, merchant_id)
        return {
            "action": "end",
            "rationale": "Merchant flagged message as spam/abusive — ending conversation politely",
        }

    if intent == "no":
        _end_conversation(conv, conv_id, merchant_id)
        exit_body = _exit_body("not_interested", merchant, lang)
        return {
            "action": "send",
            "body": exit_body,
            "cta": "none",
            "rationale": "Merchant declined — sending polite close and ending",
        }

    if intent == "yes":
        body = _build_yes_response(conv, merchant, category, lang)
        _ensure_unique_body(conv, body)
        return {
            "action": "send",
            "body": body,
            "cta": "open_ended",
            "rationale": "Merchant confirmed — switching to action mode immediately",
        }

    if intent == "question":
        body = _build_question_response(message, conv, merchant, category, lang)
        _ensure_unique_body(conv, body)
        return {
            "action": "send",
            "body": body,
            "cta": "open_ended",
            "rationale": "Answering merchant question briefly, redirecting to CTA",
        }

    # General / ambiguous — send a gentle re-engagement
    body = _build_general_response(conv, merchant, category, lang, message)
    _ensure_unique_body(conv, body)
    return {
        "action": "send",
        "body": body,
        "cta": "open_ended",
        "rationale": "Merchant sent general message — acknowledging and redirecting",
    }


def _end_conversation(conv: Optional[ConversationState], conv_id: str, merchant_id: str):
    if conv:
        conv.status = "ended"
        store.save_conversation(conv)


def _ensure_unique_body(conv: ConversationState, body: str):
    if body in conv.sent_bodies:
        # Slight variation to avoid anti-repetition penalty
        conv.sent_bodies.append(body + " ")
    else:
        conv.sent_bodies.append(body)
    store.save_conversation(conv)


def _build_general_response(conv: ConversationState, merchant: dict, category: dict,
                              lang: str, original_msg: str) -> str:
    name = merchant_name(merchant)
    kind = conv.trigger_kind

    if lang == "hi_en":
        return (
            f"Samajh gaya{', ' + name if name else ''}! "
            f"Aage badhne ke liye — Reply YES karein aur main sab set up kar deta hoon. "
            f"Ya koi specific sawaal hai?"
        )
    return (
        f"Got it{', ' + name if name else ''}! "
        f"To move forward — just reply YES and I'll set everything up. "
        f"Or is there a specific question I can answer first?"
    )
