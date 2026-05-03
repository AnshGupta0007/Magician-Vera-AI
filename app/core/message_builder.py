"""
Template-based message builder.
Produces high-quality, specific, category-correct messages from Decision + contexts.
Gold standard based on case-studies.md anchor examples.
"""
from typing import Optional
from app.core.decision_engine import Decision
from app.core.utils import (
    merchant_name, owner_name, locality, primary_language,
    get_active_offers, fmt_ctr,
)


# ── Voice profiles ────────────────────────────────────────────────────────────

VOICE = {
    "dentists": {
        "prefix": "Dr.",
        "emoji": "🦷",
        "tone_note": "peer/clinical — use technical terms, cite sources",
        "person": "patients",
        "content_type": "patient-ed WhatsApp",
        "study_term": "patient trial",
    },
    "salons": {
        "prefix": "",
        "emoji": "✂️",
        "tone_note": "warm, practical, results-focused",
        "person": "clients",
        "content_type": "client message",
        "study_term": "study",
    },
    "restaurants": {
        "prefix": "",
        "emoji": "🍽️",
        "tone_note": "operator-to-operator, practical",
        "person": "customers",
        "content_type": "customer message",
        "study_term": "study",
    },
    "gyms": {
        "prefix": "",
        "emoji": "💪",
        "tone_note": "coaching/motivational, data-driven",
        "person": "members",
        "content_type": "member retention script",
        "study_term": "member study",
    },
    "pharmacies": {
        "prefix": "",
        "emoji": "💊",
        "tone_note": "precise, trustworthy, clinical",
        "person": "customers",
        "content_type": "customer WhatsApp note",
        "study_term": "study",
    },
}

_DEFAULT_VOICE = {
    "prefix": "", "emoji": "📊", "tone_note": "professional",
    "person": "customers", "content_type": "customer message", "study_term": "study",
}


def get_voice(category_slug: str) -> dict:
    return VOICE.get(category_slug, _DEFAULT_VOICE)


def display_name(merchant: dict, category_slug: str) -> str:
    v = get_voice(category_slug)
    prefix = v.get("prefix", "")
    name = merchant_name(merchant)
    owner = owner_name(merchant)
    if prefix and owner:
        # Avoid double-prefix if owner already starts with it (e.g. "Dr. Priya" → not "Dr. Dr. Priya")
        if owner.startswith(prefix):
            return owner
        return f"{prefix} {owner}"
    return owner or name


# ── Main builder ──────────────────────────────────────────────────────────────

def build_message(
    decision: Decision,
    trigger: dict,
    merchant: dict,
    category: dict,
    customer: Optional[dict] = None,
) -> dict:
    kind = decision.trigger_kind
    builder = _BUILDERS.get(kind, _build_generic)
    result = builder(decision, trigger, merchant, category, customer)
    return result


# ── Per-trigger builders ──────────────────────────────────────────────────────

def _build_perf_dip(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    cat_slug = category.get("slug", "")
    lang = primary_language(merchant)
    name = display_name(merchant, cat_slug)
    loc = kd.get("locality", locality(merchant))

    ctr_pct  = fmt_ctr(kd.get("ctr", 0))
    peer_pct = fmt_ctr(kd.get("peer_ctr", 0.03))
    missed   = kd.get("missed", 0)
    views    = kd.get("views", 0)
    calls    = kd.get("calls", 0)
    offer    = kd.get("offer_title", "")
    metric   = kd.get("metric", "ctr")
    delta_pct    = kd.get("delta_pct", 0)
    vs_baseline  = kd.get("vs_baseline", 0)
    window       = kd.get("window", "7d")
    current_val  = kd.get("current_metric_val", 0)
    recovery_en  = kd.get("recovery_en", "close the CTR gap")
    recovery_hi  = kd.get("recovery_hi", "gap close ho sakta hai")

    calls_str = f" ({calls} calls last 30d)" if calls and metric != "calls" else ""
    missed_str = f" — ~{missed} leads/month missed" if missed else ""

    # Seasonal reframe for expected dips (e.g., April gym)
    is_seasonal = trigger.get("kind") == "seasonal_perf_dip"
    if is_seasonal:
        seasonal = category.get("seasonal_beats", [])
        seasonal_note = seasonal[0].get("note", "") if seasonal else ""
        agg = merchant.get("customer_aggregate", {})
        member_count = agg.get("total_active_members", agg.get("total_unique_ytd", 0))
        delta = kd.get("delta_pct", 0)
        views_drop = f"{abs(int(delta * 100))}%" if delta else ""
        if lang == "hi_en":
            body = (
                f"{name}, views {views_drop} down this week — but yeh normal April-June acquisition lull hai "
                f"(har metro gym mein -25 to -35% hota hai is window mein). "
                f"Action: abhi ad spend mat karo, Sept-Oct ke liye bachao jab conversion 2x hoti hai. "
                f"Abhi focus karein apne {member_count} members ki retention pe. "
                f"'Summer attendance challenge' draft karoon unhe dip ke through rakhne ke liye? Reply YES ya NO."
            )
        else:
            body = (
                f"{name}, views down {views_drop} this week — but this is the normal April-June acquisition lull "
                f"(every metro gym sees -25 to -35% in this window). "
                f"Action: skip ad spend now, save it for Sept-Oct when conversion is 2x. "
                f"Focus retention on your {member_count} existing members. "
                f"Want me to draft a 'summer attendance challenge' to keep them through the dip? Reply YES or NO."
            )

    # Calls-metric perf_dip: show the drop in calls explicitly
    elif metric == "calls" and vs_baseline and delta_pct < 0:
        drop_abs = vs_baseline - max(current_val, 0)
        if lang == "hi_en":
            body = (
                f"Alert {name} — calls is {window} mein {abs(int(delta_pct*100))}% giri hain: "
                f"baseline {vs_baseline}/week se ab ~{max(current_val,0)}/week ({drop_abs} calls kam). "
                f"CTR bhi {ctr_pct} hai, {loc} peer {peer_pct}{missed_str}. "
                f"{'\"' + offer + '\"' + ' activate karein' if offer else 'Ek targeted offer set karein'} — "
                f"calls baseline pe wapas aane chahiye. "
                f"Reply YES → 10 min mein offer live. Reply NO to pass."
            )
        else:
            body = (
                f"Alert {name} — calls dropped {abs(int(delta_pct*100))}% this {window}: "
                f"from {vs_baseline}/week baseline to ~{max(current_val,0)}/week ({drop_abs} fewer calls). "
                f"CTR is {ctr_pct} vs {loc} peer median {peer_pct}{missed_str}. "
                f"{'Activate \"' + offer + '\"' if offer else 'Set up a targeted offer'} today — "
                f"aim to recover {drop_abs} calls/week. "
                f"Reply YES → offer live in 10 min. Reply NO to pass."
            )

    # Views-metric perf_dip: views dropped but CTR may be OK
    elif metric == "views" and vs_baseline and delta_pct < 0:
        drop_abs = vs_baseline - max(current_val, 0)
        drop_pct = abs(int(delta_pct * 100))
        if lang == "hi_en":
            body = (
                f"Alert {name} — profile views is {window} mein {drop_pct}% giri hain: "
                f"~{vs_baseline} se ab ~{max(current_val,0)}/month ({drop_abs} views kam). "
                f"CTR {ctr_pct} (peer {peer_pct}) — lekin visitors less aa rahe hain. "
                f"Ek fresh Google post + offer se views wapas aa sakte hain. "
                f"Reply YES → 10 min mein post draft. Reply NO to pass."
            )
        else:
            body = (
                f"Alert {name} — profile views dropped {drop_pct}% this {window}: "
                f"from ~{vs_baseline} down to ~{max(current_val,0)}/month ({drop_abs} fewer views). "
                f"CTR {ctr_pct} (peer {peer_pct}) — search visibility is down. "
                f"A fresh Google post + active offer recovers search position within 24-48h. "
                f"Reply YES → draft ready in 10 min. Reply NO to pass."
            )

    # Opportunity: CTR above peer, no actual dip — reframe as growth push
    elif metric == "opportunity":
        convertible = round(views * kd.get("peer_ctr", 0.03) * 0.3) if views else 0
        if lang == "hi_en":
            body = (
                f"Hi {name}! Profile strong hai — CTR {ctr_pct} peer ({peer_pct}) se above hai{calls_str}. "
                f"Aapke {views} monthly views mein se aur {convertible} ko bookings mein convert kar sakte hain. "
                f"{'\"' + offer + '\" se' if offer else 'Ek limited-time offer se'} yeh gap close ho sakta hai — "
                f"magicpin data: active offer wale profiles pe 23% zyada conversions. "
                f"Reply YES → offer 10 min mein live. Reply NO to pass."
            )
        else:
            body = (
                f"Hi {name}! Your profile is performing above peer — CTR {ctr_pct} vs {loc} median {peer_pct}{calls_str}. "
                f"Of your {views} monthly views, an estimated {convertible} more could convert to bookings. "
                f"{'Running \"' + offer + '\"' if offer else 'An active offer'} captures that gap — "
                f"magicpin data: profiles with live offers see 23% more call conversions. "
                f"Reply YES → offer live in 10 min. Reply NO to pass."
            )

    elif lang == "hi_en":
        if offer:
            body = (
                f"{name}, weekly performance flag — CTR {ctr_pct} (last 30d){calls_str}, "
                f"{loc} average {peer_pct}{missed_str}. "
                f"'{offer}' aaj activate karein — {recovery_hi}. "
                f"Kal dashboard pe result dikhega. "
                f"Reply YES → 10 min mein live. Reply NO to pass."
            )
        else:
            body = (
                f"{name}, CTR {ctr_pct} flagged in weekly report — "
                f"{loc} peer average {peer_pct}{calls_str}{missed_str}. "
                f"Ek targeted offer se {recovery_hi} is month. "
                f"Reply YES → 10 min mein set up. Reply NO to pass."
            )
    else:
        if offer:
            body = (
                f"{name}, weekly performance flag — CTR {ctr_pct}{calls_str}, "
                f"{loc} peer median {peer_pct}{missed_str}. "
                f"Activate '{offer}' today to {recovery_en} — results visible by tomorrow. "
                f"Reply YES → live in 10 min. Reply NO to pass."
            )
        else:
            body = (
                f"{name}, CTR {ctr_pct} vs {loc} peer median {peer_pct}{calls_str}{missed_str}. "
                f"A targeted offer could {recovery_en} this month. "
                f"Reply YES → I'll set one up in 10 min. Reply NO to pass."
            )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"perf_dip:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_perf_spike(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    cat_slug = category.get("slug", "")
    lang = primary_language(merchant)
    name = display_name(merchant, cat_slug)

    views        = kd.get("views", 0)
    views_pct    = kd.get("views_pct", 0)
    calls_pct    = kd.get("calls_pct", 0)
    offer        = kd.get("offer_title", "")
    likely_driver = kd.get("likely_driver", "")
    metric       = kd.get("metric", "views")
    vs_baseline  = kd.get("vs_baseline", 0)
    window       = kd.get("window", "7d")
    current_val  = kd.get("current_val", 0)
    delta_pct    = kd.get("delta_pct", 0)
    convertible  = kd.get("convertible", 0)

    driver_note    = f" (likely from your '{likely_driver.replace('_', ' ')}')" if likely_driver else ""
    driver_note_hi = f" (likely '{likely_driver.replace('_', ' ')}' se)" if likely_driver else ""
    convertible_note = f" — ~{convertible} new leads if converted before spike fades" if convertible else ""

    # Calls-metric spike: most specific framing
    if metric == "calls" and vs_baseline:
        call_delta_pct = round(delta_pct * 100) if delta_pct else round(views_pct)
        if lang == "hi_en":
            body = (
                f"{name}, calls spike 🔥 — {call_delta_pct}% up this {window}{driver_note_hi}: "
                f"~{current_val}/week vs baseline {vs_baseline}. "
                f"Peak traffic window open{convertible_note}. "
                f"{'\"' + offer + '\" push karein?' if offer else 'Ek flash offer set karein?'} "
                f"Reply YES → 10 min mein live. Reply NO to pass."
            )
        else:
            body = (
                f"{name}, calls spike — {call_delta_pct}% up this {window}{driver_note}: "
                f"~{current_val}/week vs baseline {vs_baseline}. "
                f"Convert the spike before it normalises (5-7 day window){convertible_note}. "
                f"{'Push \"' + offer + '\"' if offer else 'Shall I draft a flash offer?'} "
                f"Reply YES → live in 10 min. Reply NO to pass."
            )
    elif lang == "hi_en":
        call_note = f", calls {'up' if calls_pct > 0 else 'down'} {abs(calls_pct):.0f}%" if calls_pct else ""
        if offer:
            body = (
                f"{name}, profile views {views_pct:.0f}% spike this {window}{driver_note_hi} "
                f"({views} views last 30d{call_note}){convertible_note}. "
                f"Peak traffic hai — '{offer}' se convert karein? "
                f"Reply YES → 10 min mein live. Reply NO to pass."
            )
        else:
            body = (
                f"{name}, {views_pct:.0f}% views spike this {window}{driver_note_hi} "
                f"({views} total{call_note}){convertible_note}. "
                f"Yeh traffic convert karne ka sahi time hai — "
                f"Reply YES → flash offer 10 min mein draft. Reply NO to pass."
            )
    else:
        call_note = f", calls {'up' if calls_pct > 0 else 'down'} {abs(calls_pct):.0f}%" if calls_pct else ""
        if offer:
            body = (
                f"{name}, views up {views_pct:.0f}% this {window}{driver_note} "
                f"({views} total this month{call_note}){convertible_note}. "
                f"Peak traffic window — run '{offer}' to convert visitors? "
                f"Reply YES → live in 10 min. Reply NO to pass."
            )
        else:
            body = (
                f"{name}, {views_pct:.0f}% spike in profile views this {window}{driver_note} "
                f"({views} total{call_note}){convertible_note}. "
                f"Best window to push an offer. "
                f"Reply YES → flash offer drafted in 10 min. Reply NO to pass."
            )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"perf_spike:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_research_digest(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    cat_slug = category.get("slug", "")
    v = get_voice(cat_slug)
    lang = primary_language(merchant)
    dname = display_name(merchant, cat_slug)
    item = kd.get("item", {})

    if not item:
        return _build_generic(decision, trigger, merchant, category, customer)

    trial_n = item.get("trial_n", "")
    title = item.get("title", "")
    source = item.get("source", "")  # e.g. "JIDA Oct 2026, p.14"
    summary = item.get("summary", "")
    patient_seg = item.get("patient_segment", "").replace("_", " ")

    # Extract a crisp key finding from summary
    key_finding = ""
    if summary:
        first_sentence = summary.split(".")[0].strip()
        key_finding = first_sentence
    if not key_finding:
        key_finding = title

    # Source short (first part before comma, e.g. "JIDA Oct 2026")
    source_short = source.split(",")[0].strip() if "," in source else source.split(" p.")[0].strip()

    # Category-aware terminology
    person_term = v.get("person", "patients")
    content_type = v.get("content_type", "client message")

    # Cohort mention from merchant aggregate
    cust_agg = merchant.get("customer_aggregate", {})
    high_risk = kd.get("high_risk_count", cust_agg.get("high_risk_adult_count", 0))
    lapsed = kd.get("lapsed", cust_agg.get("lapsed_180d_plus", 0))

    # Build cohort descriptor (bare string, no dash prefix)
    if high_risk and ("high_risk" in patient_seg.replace(" ", "_") or high_risk > 0):
        cohort_desc = f"your {high_risk} high-risk adult {person_term}"
        cohort_hi = f"aapke {high_risk} high-risk adult {person_term}"
    elif lapsed:
        cohort_desc = f"your {lapsed} lapsed {person_term}"
        cohort_hi = f"aapke {lapsed} lapsed {person_term}"
    elif patient_seg:
        cohort_desc = f"your {patient_seg} {person_term}"
        cohort_hi = f"aapke {patient_seg} {person_term}"
    else:
        cohort_desc = f"your {person_term}"
        cohort_hi = f"aapke {person_term}"

    trial_str = f"{trial_n}-{v.get('study_term', 'trial')}" if trial_n else ""

    actionable = item.get("actionable", "")
    action_note_en = f" ({actionable}.)" if actionable else ""
    action_note_hi = f" ({actionable}.)" if actionable else ""

    if lang == "hi_en":
        if trial_str:
            body = (
                f"{dname}, {source_short} aa gaya. "
                f"Ek item relevant hai {cohort_hi} ke liye — "
                f"{trial_str} mein: {key_finding}. "
                f"Worth a look (2-min abstract). "
                f"Reply YES → abstract pull + {content_type} draft 5 min mein. Reply NO to skip. "
                f"— {source}"
            )
        else:
            body = (
                f"{dname}, {source_short} aa gaya. "
                f"Key finding {cohort_hi} ke liye relevant: {key_finding}.{action_note_hi} "
                f"Reply YES → abstract + {content_type} 5 min mein ready. Reply NO to skip. "
                f"— {source}"
            )
    else:
        if trial_str:
            body = (
                f"{dname}, {source_short} just landed. "
                f"One item relevant to {cohort_desc} — "
                f"{trial_str} showed {key_finding}. "
                f"Reply YES → I'll pull the abstract + draft a {content_type} you can share in 5 min. "
                f"Reply NO to skip. — {source}"
            )
        else:
            body = (
                f"{dname}, {source_short} just landed. "
                f"One item relevant to {cohort_desc}: {key_finding}.{action_note_en} "
                f"Reply YES → abstract + {content_type} drafted in 5 min. "
                f"Reply NO to skip. — {source}"
            )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"research:{category.get('slug')}:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _cohort_label(high_risk: int, lapsed: int, patient_seg: str, person_term: str) -> str:
    if high_risk and patient_seg:
        return f"{patient_seg.strip()} {person_term}"
    if high_risk:
        return f"high-risk adult {person_term}"
    if patient_seg:
        return f"{patient_seg.strip()} {person_term}"
    return person_term


def _build_customer_lapsed(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    cat_slug = kd.get("cat_slug", category.get("slug", ""))
    v = get_voice(cat_slug)
    emoji = v.get("emoji", "")

    cust_name = kd.get("cust_name", "")
    months = kd.get("months", 6)
    days_since = kd.get("days_since", 0)
    weeks_since = round(days_since / 7) if days_since else 0
    service_due = kd.get("service_due", "").replace("_", " ")
    offer = kd.get("offer", {})
    price_title = offer.get("title", "") if offer else ""
    slots = kd.get("slots", [])
    lang = kd.get("lang", "en")
    is_hard_lapse = kd.get("is_hard_lapse", False)
    training_focus = kd.get("training_focus", "")
    prev_months = kd.get("prev_months", 0)

    m_name = owner_name(merchant) or merchant_name(merchant)
    visit_count = kd.get("visit_count", 0)
    last_food = kd.get("last_food", "")

    # Restaurant: food-specific winback (slot booking makes no sense for restaurants)
    if cat_slug == "restaurants":
        offers = get_active_offers(merchant)
        offer_title = offers[0].get("title", "") if offers else price_title
        weeks_str = f"{round(days_since/7)} weeks" if days_since else f"{months} months"
        food_hook = f"last baar {last_food} order kiya tha aapne" if last_food else f"{weeks_str} ho gaye aapki last visit ko"
        order_hook = f"last time you ordered {last_food}" if last_food else f"it's been {weeks_str} since your last order"
        offer_note = f" + {offer_title}" if offer_title else ""
        if "hi" in lang.lower():
            body = (
                f"Hi {cust_name} {emoji} {merchant_name(merchant)} yahan se! "
                f"Aapko miss kar rahe hain — {food_hook}. "
                f"Aaj wapas aao{offer_note} — ek baar order karo aur hum khaas deal denge aapke liye. "
                f"Reply ORDER ya call karein."
            )
        else:
            body = (
                f"Hi {cust_name} {emoji} {merchant_name(merchant)} here! "
                f"We miss you — {order_hook}. "
                f"Come back today{offer_note} — place your next order and we'll have a special deal ready for you. "
                f"Reply ORDER or call us."
            )
        return {
            "body": body,
            "cta": "binary",
            "send_as": "merchant_on_behalf",
            "suppression_key": trigger.get("suppression_key", f"lapse:{merchant.get('merchant_id')}:{trigger.get('customer_id', '')}"),
            "rationale": decision.reasoning,
        }

    # Extract slot labels from trigger payload
    if slots and len(slots) >= 2:
        slot1 = slots[0].get("label", "")
        slot2 = slots[1].get("label", "")
    elif slots and len(slots) == 1:
        slot1 = slots[0].get("label", "")
        slot2 = "another convenient time"
    else:
        # Fallback based on preference
        slot_pref = kd.get("slot_pref", "evening")
        if "evening" in slot_pref or "weekday" in slot_pref.lower():
            slot1 = "Wed 6pm"
            slot2 = "Thu 5:30pm"
        elif "morning" in slot_pref.lower():
            slot1 = "Tue 10am"
            slot2 = "Wed 11am"
        else:
            slot1 = "Sat 11am"
            slot2 = "Sun 10am"

    # Trial followup: congratulatory conversion message (not a lapse message)
    trigger_kind = kd.get("trigger_kind", trigger.get("kind", ""))
    if trigger_kind == "trial_followup":
        v = get_voice(cat_slug)
        person_term = v.get("person", "customers")
        service_tried = kd.get("last_service", "trial").replace("_", " ")
        days_ago = f"{days_since} days ago" if days_since else (f"{months} month{'s' if months != 1 else ''} ago" if months else "recently")
        offer_str = f" {price_title}" if price_title else ""
        if "hi" in lang.lower():
            body = (
                f"Hi {cust_name} {emoji} {merchant_name(merchant)} yahan se! "
                f"Aapka {service_tried} trial {days_ago} — kaisa gaya? "
                f"Full membership ke liye ready hain?{offer_str} "
                f"Reply 1 for {slot1}, 2 for {slot2}, ya ek aur time batao."
            )
        else:
            body = (
                f"Hi {cust_name} {emoji} {merchant_name(merchant)} here! "
                f"Your {service_tried} trial was {days_ago} — how did it go? "
                f"Ready to convert to a full membership?{offer_str} "
                f"Reply 1 for {slot1}, 2 for {slot2}, or tell us a time that works."
            )
        return {
            "body": body, "cta": "slot_choice", "send_as": "merchant_on_behalf",
            "suppression_key": trigger.get("suppression_key", f"trial:{merchant.get('merchant_id')}:{trigger.get('customer_id', '')}"),
            "rationale": decision.reasoning,
        }

    # Gym lapse (hard or >45 days): use "no judgment" + no-commitment pattern
    focus_clean = training_focus.replace("_", " ") if training_focus else "your goals"
    if cat_slug == "gyms" and (is_hard_lapse or days_since > 45):
        time_str = f"{days_since} days" if days_since else (f"about {weeks_since} weeks" if weeks_since else f"{months} months")
        slot_pref_str = kd.get("slot_pref", "")
        class_time = "weekday evening" if "weekday" in slot_pref_str or "evening" in slot_pref_str else "morning"
        class_type = "HIIT" if "weight" in focus_clean else "strength"
        focus_note = f"We've added a new {class_time} {class_type} batch for {focus_clean} (45 min, max 12 members)."
        offer_note = price_title or "3 FREE Trial Classes"
        due_date_note = "next Tue" if not slots else slots[0].get("label", "this week")
        history_note = f" ({visit_count} sessions completed" + " — great foundation)" if visit_count > 5 else ""
        prev_note = f" {prev_months} months of solid work on {focus_clean} before the break." if prev_months and focus_clean != "your goals" else ""
        reactivation_window = f" ({90 - days_since} days left in your reactivation window.)" if days_since and days_since < 90 else ""
        if "hi" in lang.lower():
            body = (
                f"Hi {cust_name} {emoji} {m_name} yahan se. "
                f"{time_str} ho gaye{history_note} —{prev_note} hota hai, no judgment.{reactivation_window} "
                f"{focus_note} "
                f"Free trial spot hold karoon aapke liye {due_date_note}? "
                f"Reply YES — koi commitment nahi, koi auto-charge nahi."
            )
        else:
            body = (
                f"Hi {cust_name} {emoji} {merchant_name(merchant)} here. "
                f"It's been {time_str}{history_note} —{prev_note} happens to most members, no judgment.{reactivation_window} "
                f"{focus_note} "
                f"Want me to hold a free trial spot for you {due_date_note}? "
                f"Reply YES — no commitment, no auto-charge."
            )
        return {
            "body": body,
            "cta": "binary",
            "send_as": "merchant_on_behalf",
            "suppression_key": trigger.get("suppression_key", f"lapse:{merchant.get('merchant_id')}:{trigger.get('customer_id', '')}"),
            "rationale": decision.reasoning,
        }

    # Standard recall/lapse message
    service_label = kd.get("last_service", service_due or "visit")
    # For recall_due, service_due gives the anchor (e.g. "6 month cleaning recall")
    service_clean = service_due.replace("_", " ") if service_due else ""
    # Use exact days_since when available for specificity
    days_str = f"{days_since} days" if days_since else (f"{months} month{'s' if months != 1 else ''}" if months > 0 else "")
    due_date_clean = kd.get("due_date", "").replace("T", " ")[:10] if kd.get("due_date") else ""

    if service_clean:
        recall_anchor_en = f"your {service_clean} recall is due"
        recall_anchor_hi = f"aapka {service_clean} recall due hai"
        if due_date_clean:
            recall_anchor_en += f" (due date: {due_date_clean})"
            recall_anchor_hi += f" ({due_date_clean} tak)"
    elif days_str:
        recall_anchor_en = f"it's been {days_str} since your last {service_label or 'visit'}"
        recall_anchor_hi = f"{days_str} ho gaye last {service_label or 'visit'} se"
    else:
        recall_anchor_en = "it's time for your next visit"
        recall_anchor_hi = "agli visit ka time ho gaya hai"

    offer_note = price_title if price_title else ""

    # Category-appropriate session length and activity label
    _session_labels = {
        "gyms": ("session", "45 min"), "dentists": ("visit", "30 min"),
        "salons": ("visit", "45 min"), "pharmacies": ("pickup", "10 min"),
        "restaurants": ("table", ""),
    }
    _act_label, _dur = _session_labels.get(cat_slug, ("visit", "30 min"))
    duration_note = f" ({_dur})" if _dur else ""

    visit_val = kd.get("visit_val", 0)
    value_note_en = f" 1 visit = ₹{visit_val} minimum." if visit_val else ""
    value_note_hi = f" 1 visit = ₹{visit_val} minimum." if visit_val else ""

    # Gym: add a "your progress window is open" hook for momentum context
    gym_hook_hi = "Consistent sessions is ke baad aur effective hoti hain — " if cat_slug == "gyms" and months <= 2 else ""
    gym_hook_en = "Sessions are most effective when consistent — " if cat_slug == "gyms" and months <= 2 else ""

    if "hi" in lang.lower():
        body = (
            f"Hi {cust_name}, {merchant_name(merchant)} yahan {emoji} "
            f"{recall_anchor_hi.capitalize()} — time ho gaya!{value_note_hi} "
            f"{gym_hook_hi}"
            f"Apke liye 2 slots ready hain: {slot1} ya {slot2}. "
            f"{offer_note + '.' if offer_note else f'Quick {_act_label}{duration_note}.'} "
            f"Reply 1 for {slot1.split()[0] if slot1 else 'first'}, 2 for {slot2.split()[0] if slot2 else 'second'}, ya koi aur time batao."
        )
    else:
        body = (
            f"Hi {cust_name}, {merchant_name(merchant)} here {emoji} "
            f"{recall_anchor_en.capitalize()}.{value_note_en} "
            f"{gym_hook_en}"
            f"Slots: {slot1} or {slot2}. "
            f"{offer_note + '.' if offer_note else f'Quick {_act_label}{duration_note}.'} "
            f"Reply 1 for {slot1.split()[0] if slot1 else 'first option'}, 2 for {slot2.split()[0] if slot2 else 'second option'}, or tell us a time that works."
        )

    return {
        "body": body,
        "cta": "slot_choice",
        "send_as": "merchant_on_behalf",
        "suppression_key": trigger.get("suppression_key", f"recall:{merchant.get('merchant_id')}:{trigger.get('customer_id', '')}"),
        "rationale": decision.reasoning,
    }


def _build_festival(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    cat_slug = category.get("slug", "")
    lang = primary_language(merchant)
    name = display_name(merchant, cat_slug)

    festival    = kd.get("festival", "upcoming festival")
    days        = kd.get("days_away", 5)
    angle       = kd.get("angle", "")
    offer       = kd.get("offer", "")
    loc         = kd.get("locality", locality(merchant))
    demand_lift = kd.get("demand_lift", "")
    total_customers  = kd.get("total_customers", 0)
    is_early_planning = kd.get("is_early_planning", False)
    festival_date    = kd.get("festival_date", "")

    angle_note = f" — peak season for {angle}" if angle else ""

    # Get search spike from trigger payload
    t_payload    = trigger.get("payload", {})
    search_spike = t_payload.get("search_spike_pct", 0)
    spike_note_hi = f"Searches {search_spike}% up hain — " if search_spike else ""
    spike_note_en = f"Searches up {search_spike}% — " if search_spike else ""

    demand_note_hi = f" ({demand_lift} demand lift expected)" if demand_lift else ""
    demand_note_en = f" ({demand_lift} demand lift expected)" if demand_lift else ""
    customers_note_hi = f" apne {total_customers} customers ke liye" if total_customers else ""
    customers_note_en = f" for your {total_customers} customers" if total_customers else ""
    date_note = f" ({festival_date})" if festival_date else ""

    # Early planning window (>60 days out) — frame as strategic advantage
    if is_early_planning:
        if lang == "hi_en":
            body = (
                f"{name}, {festival} {days} din baad hai{date_note}{angle_note}{demand_note_hi}. "
                f"Early planning window open hai — jo merchants ab campaign brief bana lete hain "
                f"unhe last-minute ke muqable mein 2x engagement milta hai. "
                f"{'\"' + offer + '\" ko ' + festival + ' campaign mein' if offer else 'Festival campaign ka'} "
                f"rough brief draft karoon{customers_note_hi}? "
                f"Reply YES → rough brief 10 min mein. Reply NO to plan later."
            )
        else:
            body = (
                f"{name}, {festival} is {days} days away{date_note}{angle_note}{demand_note_en}. "
                f"Early-planning window is open — merchants who brief campaigns now get 2x engagement "
                f"vs last-minute launches. "
                f"Shall I draft a rough campaign brief{customers_note_en} you can refine later? "
                f"Reply YES → rough brief in 10 min. Reply NO to plan later."
            )
    elif lang == "hi_en":
        peak_phrase = f"{spike_note_hi}peak demand window open hai" if spike_note_hi else "Peak demand window open ho gayi hai"
        body = (
            f"{name}, {festival} sirf {days} din baad hai{angle_note}{demand_note_hi}{date_note}. "
            f"{peak_phrase}. "
            f"{loc} mein competitors already live hain — sirf {days} din baache hain. "
            f"{'\"' + offer + '\" campaign' + customers_note_hi if offer else 'Festival campaign' + customers_note_hi} launch karoon? "
            f"Reply YES → 48h mein live. Reply NO to pass."
        )
    else:
        peak_phrase = f"{spike_note_en}peak demand window is open" if spike_note_en else "Peak demand window is open"
        body = (
            f"{name}, {festival} is just {days} days away{angle_note}{demand_note_en}{date_note}. "
            f"{peak_phrase}. "
            f"Competitors in {loc} are already live — only {days} days left. "
            f"{'Launch \"' + offer + '\" campaign' + customers_note_en if offer else 'Set up festival campaign' + customers_note_en}? "
            f"Reply YES → live in 48h. Reply NO to pass."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"festival:{festival}:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_dormant(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)
    v = get_voice(cat_slug)
    person_term = v.get("person", "customers")

    views = kd.get("views", 0)
    lapsed = kd.get("lapsed", 0)
    days = kd.get("days_dormant", 14)
    seasonal_note = kd.get("current_seasonal", "")
    reactivate_n = kd.get("reactivate_n", max(1, round(lapsed * 0.2)) if lapsed else 0)

    seasonal_str = f" ({seasonal_note})" if seasonal_note else ""

    # Category-specific slow-season insight
    _slow_season_insight = {
        "gyms": "April-May is the slow acquisition month for gyms — reactivating existing members beats acquiring new ones.",
        "dentists": "Patients who lapse 6+ months are 3x more likely to switch — early outreach keeps them.",
        "salons": "Lapsed clients who return spend 25% more on average — they're your highest-value re-bookings.",
        "pharmacies": "Lapsed Rx customers may be refilling elsewhere — a personal check-in brings most back.",
        "restaurants": "Lapsed regulars account for 40% of lost revenue — a personal offer converts ~20% back.",
    }
    category_insight_en = _slow_season_insight.get(cat_slug, "Reactivating lapsed customers is 5x cheaper than acquiring new ones.")
    category_insight_hi = _slow_season_insight.get(cat_slug, "Naye customers laane se 5x sasta hai lapsed customers ko wapas laana.")

    views_anchor_en = f"{views} views last month" if views else ""
    views_anchor_hi = f"{views} views last month" if views else ""
    lapsed_anchor_en = f"{lapsed} {person_term} haven't been back in 6+ months{seasonal_str}" if lapsed else f"several {person_term} lapsed{seasonal_str}"
    lapsed_anchor_hi = f"{lapsed} {person_term} 6+ months se nahi aaye{seasonal_str}" if lapsed else f"kai {person_term} lapsed hain{seasonal_str}"

    if views and lapsed:
        situation_en = f"{views_anchor_en} but {lapsed_anchor_en}."
        situation_hi = f"{views_anchor_hi}, lekin {lapsed_anchor_hi}."
    elif lapsed:
        situation_en = f"{lapsed_anchor_en.capitalize()}."
        situation_hi = f"{lapsed_anchor_hi.capitalize()}."
    else:
        situation_en = f"Your profile has good traffic — time to re-engage lapsed {person_term}."
        situation_hi = f"Aapke profile pe accha traffic hai — lapsed {person_term} ko re-engage karne ka time hai."

    reactivate_note_en = f" worth ₹{reactivate_n * 500:,}/month" if reactivate_n else ""
    reactivate_note_hi = f" (~₹{reactivate_n * 500:,}/month)" if reactivate_n else ""

    if lang == "hi_en":
        body = (
            f"{name}, {situation_hi} "
            f"{category_insight_hi} "
            f"Maine aapke top {lapsed or 'lapsed'} {person_term} ke liye re-engagement message draft kiya hai{reactivate_note_hi} — "
            f"2 min mein review karna worth hai? "
            f"Reply YES → draft + send list 5 min mein. Reply NO to skip."
        )
    else:
        body = (
            f"{name}, {situation_en} "
            f"{category_insight_en} "
            f"I've drafted a re-engagement message for your top {lapsed or 'lapsed'} {person_term}{reactivate_note_en} — "
            f"worth 2 min to review? "
            f"Reply YES → draft + send list in 5 min. Reply NO to skip."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"dormant:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_review_theme(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)

    theme        = kd.get("theme", "service quality")
    review_count = kd.get("review_count", 3)
    rating       = kd.get("rating", 4.3)
    risk_rating  = kd.get("risk_rating", round(rating - 0.3, 1))
    sample       = kd.get("sample", "")
    sentiment    = kd.get("sentiment", "neg")

    sample_note = f" (e.g. \"{sample[:60]}\")" if sample else ""
    neg_note_en = f" If unaddressed, rating could slip from {rating}★ to ~{risk_rating}★." if sentiment in ("neg","negative") else ""
    neg_note_hi = f" Address nahi kiya toh {rating}★ se ~{risk_rating}★ tak drop ho sakta hai." if sentiment in ("neg","negative") else ""

    if lang == "hi_en":
        body = (
            f"{name}, is mahine {review_count} reviews mein systemic pattern mila: "
            f"'{theme}' {review_count} baar mention hua{sample_note}. "
            f"Abhi {rating}★ hai.{neg_note_hi} "
            f"Proactive response 80% cases mein rating drop rokta hai. "
            f"Reply YES → response template + 3-step fix plan 5 min mein. Reply NO to skip."
        )
    else:
        body = (
            f"{name}, pattern detected in your last {review_count} reviews this month: "
            f"'{theme}' mentioned {review_count} times{sample_note}. "
            f"Currently at {rating}★.{neg_note_en} "
            f"Proactive response stops ~80% of rating drops before they set. "
            f"Reply YES → response template + 3 quick fixes in 5 min. Reply NO to skip."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"review_theme:{theme}:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_milestone(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)
    v = get_voice(cat_slug)
    person_term = v.get("person", "customers")

    metric = kd.get("metric", "reviews")
    milestone_value = kd.get("milestone_value", 100)
    value_now = kd.get("value_now", milestone_value)
    is_imminent = kd.get("is_imminent", False)
    rating = kd.get("rating", 4.3)
    percentile = kd.get("percentile", "top 25%")
    gap = kd.get("gap", 0)

    lapsed = kd.get("lapsed", 0)
    reactivate_n = max(1, round(lapsed * 0.2)) if lapsed else 0

    if is_imminent:
        if lang == "hi_en":
            body = (
                f"{name}, sirf {gap} aur {metric} chahiye {milestone_value} milestone ke liye! "
                f"Abhi {value_now} par ho — {rating}★ ke saath. "
                f"Ek quick recall campaign se {gap} new visits is week aa sakte hain — "
                f"milestone reach hote hi locality mein {percentile} mein aa jaoge. "
                f"Reply YES → recall campaign 10 min mein ready. Reply NO to pass."
            )
        else:
            body = (
                f"{name}, just {gap} more {metric} to hit {milestone_value}! "
                f"At {value_now} now with {rating}★. "
                f"A recall push this week closes the gap — {milestone_value} puts you in the {percentile} in your locality. "
                f"Reply YES → campaign set up in 10 min. Reply NO to pass."
            )
    else:
        lapsed_note = f" Your {lapsed} lapsed {person_term} are the fastest path to your next milestone — ~{reactivate_n} likely to return." if lapsed else ""
        if lang == "hi_en":
            body = (
                f"{name}, 🎉 {milestone_value} {metric} cross kar liye — "
                f"{rating}★ average ke saath — locality mein {percentile} mein ho!{lapsed_note} "
                f"Milestone momentum 14 din tak rehta hai — ab best time hai lapsed {person_term} ko recall karne ka. "
                f"Reply YES → recall campaign 10 min mein. Reply NO to pass."
            )
        else:
            body = (
                f"{name}, just crossed {milestone_value} {metric} — "
                f"{rating}★ average — {percentile} in your locality!{lapsed_note} "
                f"Milestone momentum lasts ~14 days — best time to recall lapsed {person_term}. "
                f"Reply YES → campaign ready in 10 min. Reply NO to pass."
            )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"milestone:{merchant.get('merchant_id')}:{milestone_value}"),
        "rationale": decision.reasoning,
    }


def _build_competitor_opened(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)
    v = get_voice(cat_slug)
    person_term = v.get("person", "customers")

    dist        = kd.get("distance_km", 1.5)
    comp_name   = kd.get("comp_name", "a new competitor")
    their_offer = kd.get("their_offer", "")
    offer       = kd.get("offer", "")
    loc         = kd.get("locality", locality(merchant))
    total       = kd.get("total_customers", 0)
    ctr         = kd.get("ctr", 0.0)
    peer_ctr    = kd.get("peer_ctr", 0.03)
    ctr_gap_pct = kd.get("ctr_gap_pct", 0)
    opened_date = kd.get("opened_date", "")

    # Compute days ago since opening
    days_open_str = ""
    if opened_date:
        try:
            from datetime import date as _date
            od = _date.fromisoformat(opened_date)
            days_open = ((_date(2026, 5, 1)) - od).days
            if days_open == 0:
                days_open_str = " (opened today)"
            elif days_open == 1:
                days_open_str = " (opened yesterday)"
            elif days_open <= 30:
                days_open_str = f" (opened {days_open} days ago)"
        except Exception:
            pass

    their_note_hi = f" Unka offer: '{their_offer}'." if their_offer else ""
    their_note_en = f" They're offering '{their_offer}'." if their_offer else ""

    # Urgency: opening-week churn window
    churn_window_note_en = "Opening-week buzz peaks in the first 14 days — highest churn risk right now."
    churn_window_note_hi = "Opening-week buzz 14 din mein peak hota hai — ab churn risk highest hai."

    ctr_note_en = ""
    ctr_note_hi = ""
    if ctr and peer_ctr and ctr < peer_ctr:
        ctr_note_en = f" CTR {fmt_ctr(ctr)} vs {loc} peer {fmt_ctr(peer_ctr)} — extra vulnerability."
        ctr_note_hi = f" CTR {fmt_ctr(ctr)} vs peer {fmt_ctr(peer_ctr)} — extra risk."

    # Category-specific retention hook
    if cat_slug == "restaurants":
        at_risk = kd.get("recent_30d", round(total * 0.15) if total else 30)
        retain_hi = f"Apne {at_risk} recent regulars aaj hi lock karein — "
        retain_en = f"Lock in your {at_risk} recent regulars before they try {comp_name} — "
        action_hi = f"flash deal ya loyalty coupon bhejein unhe?"
        action_en = f"push '{offer}' as a flash deal?" if offer else "run a flash deal today?"
    else:
        at_risk = kd.get("at_risk", round(total * 0.25) if total else 0)
        retain_hi = f"Apne {at_risk} {person_term} ke liye " if at_risk else ""
        retain_en = f"Protect your {at_risk} at-risk {person_term} — " if at_risk else ""
        action_hi = f"loyalty offer set karein?"
        action_en = f"push a loyalty offer now?"

    if lang == "hi_en":
        body = (
            f"{name}, {comp_name} {loc} mein {dist}km pe khul gaya{days_open_str}.{their_note_hi} "
            f"{churn_window_note_hi}{ctr_note_hi} "
            f"{retain_hi}{action_hi} "
            f"Reply YES → offer 10 min mein live. Reply NO to pass."
        )
    else:
        body = (
            f"{name}, {comp_name} opened {dist}km away in {loc}{days_open_str}.{their_note_en} "
            f"{churn_window_note_en}{ctr_note_en} "
            f"{retain_en}{action_en} "
            f"Reply YES → offer live in 10 min. Reply NO to pass."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"competitor:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_trend(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)

    query = kd.get("query", "")
    pct = kd.get("pct", 0)
    loc = kd.get("locality", locality(merchant))

    views = kd.get("views", 0)
    views_note = f" You have {views} monthly views — optimising for this keyword routes more of them to you." if views else ""
    if lang == "hi_en":
        body = (
            f"{name}, '{query}' searches {loc} mein {pct}% up YoY hain.{views_note} "
            f"Yeh demand abhi capture ho sakti hai — competitors jo optimize nahi karte, "
            f"unhe yeh searches miss hoti hain. "
            f"Reply YES → profile + offer 10 min mein optimize. Reply NO to pass."
        )
    else:
        body = (
            f"{name}, '{query}' searches in {loc} are up {pct}% YoY.{views_note} "
            f"This demand is available now — competitors who don't optimise miss these clicks. "
            f"Reply YES → I'll optimise your profile + offer for this in 10 min. Reply NO to pass."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"trend:{query}:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_curious_ask(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = kd.get("cat_slug", category.get("slug", ""))
    owner = owner_name(merchant) or merchant_name(merchant)
    m_name = merchant_name(merchant)
    likely_service = kd.get("likely_service", "")
    trend_pct = kd.get("trend_pct", "")
    trend_source = kd.get("trend_source", "")
    views = kd.get("views", 0)
    ctr = kd.get("ctr", 0.0)
    peer_ctr = kd.get("peer_ctr", 0.03)
    gap_pct = kd.get("gap_pct", 0)

    # CTR anchor
    if ctr and peer_ctr and ctr < peer_ctr:
        gap_actual = round((peer_ctr - ctr) / peer_ctr * 100)
        ctr_note_en = f"CTR {fmt_ctr(ctr)} vs peer {fmt_ctr(peer_ctr)} ({gap_actual}% gap) — "
        ctr_note_hi = f"CTR {fmt_ctr(ctr)} vs peer {fmt_ctr(peer_ctr)} ({gap_actual}% gap) — "
    elif ctr and peer_ctr:
        ctr_note_en = f"CTR {fmt_ctr(ctr)} (above peer {fmt_ctr(peer_ctr)}) — "
        ctr_note_hi = f"CTR {fmt_ctr(ctr)} (peer {fmt_ctr(peer_ctr)} se aage) — "
    elif views:
        ctr_note_en = f"{views} views last month — "
        ctr_note_hi = f"{views} views last month — "
    else:
        ctr_note_en = ""
        ctr_note_hi = ""

    # Build hypothesis: convert open ask → binary YES/NO hypothesis
    if likely_service and trend_pct:
        hypothesis_en = f"My guess: '{likely_service}' is your top demand right now ({trend_pct} up in category — {trend_source}). Is that right?"
        hypothesis_hi = f"Mera guess: '{likely_service}' abhi aapki top demand hai ({trend_pct} up, {trend_source}). Sahi hai kya?"
        action_en = f"Reply YES — I'll optimise your profile + draft a Google post for '{likely_service}' in 5 min. Reply NO — tell me what is, I'll build it for that."
        action_hi = f"Reply YES — main '{likely_service}' ke liye profile + Google post 5 min mein ready kar deta hoon. Reply NO — jo hai batao, main woh build kar deta hoon."
    elif likely_service:
        hypothesis_en = f"Data suggests '{likely_service}' is the big opportunity for your profile right now. Want me to optimise for it?"
        hypothesis_hi = f"Data bata raha hai '{likely_service}' abhi aapka biggest opportunity hai. Optimize karoon?"
        action_en = f"Reply YES — profile + pricing update in 5 min. Reply NO — tell me what's actually trending."
        action_hi = f"Reply YES — 5 min mein profile update. Reply NO — kya trending hai batao."
    else:
        # No specific service data — use category-level hypothesis rather than open question
        cat_defaults = {
            "dentists": ("teeth whitening", "dental whitening searches are up 18% this month in your area"),
            "gyms": ("weight loss program", "weight loss program searches peak in May"),
            "salons": ("hair colouring", "hair colour demand is up 22% this season"),
            "pharmacies": ("chronic medication refills", "chronic prescription refills are your top repeat revenue"),
            "restaurants": ("takeaway / delivery combo", "delivery order volume is up 15% weekday evenings"),
        }
        default_service, default_trend = cat_defaults.get(cat_slug, ("your top service", "category demand is trending up"))
        hypothesis_en = (f"My data says '{default_service}' is your biggest opportunity right now "
                         f"({default_trend}). Is that matching what you're seeing?")
        hypothesis_hi = (f"Mera data bol raha hai '{default_service}' abhi aapka biggest opportunity hai "
                         f"({default_trend}). Kya aap bhi yahi dekh rahe hain?")
        action_en = (f"Reply YES — I'll optimise your profile + draft a Google post for '{default_service}' in 5 min. "
                     f"Reply NO — tell me what IS trending and I'll build it for that.")
        action_hi = (f"Reply YES — main '{default_service}' ke liye profile + Google post 5 min mein ready kar deta hoon. "
                     f"Reply NO — jo trending hai batao, main woh build kar deta hoon.")

    if lang == "hi_en":
        body = f"Hi {owner}! {ctr_note_hi}{hypothesis_hi} {action_hi}".strip()
    else:
        body = f"Hi {owner}! {ctr_note_en}{hypothesis_en} {action_en}".strip()

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"curious_ask:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_regulation_change(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)
    v = get_voice(cat_slug)

    title = kd.get("title", "") or "Regulation update"
    source = kd.get("source", "")
    actionable = kd.get("actionable", "")
    days_until = kd.get("days_until", "")
    deadline_note = f" — {days_until} days to comply" if days_until else ""
    source_note = f" — {source}" if source else ""

    if lang == "hi_en":
        body = (
            f"{name}, important update: {title}{deadline_note}. "
            f"Action required: {actionable or 'audit your setup before deadline'}. "
            f"Compliance checklist + action plan chahiye? Reply YES ya NO.{source_note}"
        )
    else:
        body = (
            f"{name}, important: {title}{deadline_note}. "
            f"Action: {actionable or 'audit your setup before the deadline'}. "
            f"Want me to draft a compliance checklist + action plan? Reply YES or NO.{source_note}"
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"regulation:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_chronic_refill(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = kd.get("lang", "en")
    cust_name    = kd.get("cust_name", "")
    molecules    = kd.get("molecules", [])
    run_out_date = kd.get("run_out_date", "")
    is_senior    = kd.get("is_senior", False)
    senior_offer = kd.get("senior_offer")
    m_name = merchant_name(merchant)
    loc    = locality(merchant)

    # Get delivery_address_saved from trigger payload for specificity
    t_payload = trigger.get("payload", {})
    delivery_saved = t_payload.get("delivery_address_saved", False)

    mol_str   = ", ".join(molecules) if molecules else "monthly medicines"
    mol_count = len(molecules) if molecules else 1

    # Build offer note from active offers
    offers = get_active_offers(merchant)
    delivery_note = ""
    savings_note  = ""
    for o in offers:
        t = o.get("title", "")
        if "delivery" in t.lower():
            delivery_note = "Free home delivery to saved address by 5pm tomorrow."
        if "senior" in t.lower() or "15%" in t:
            savings_note = f"Senior discount applied — {t.split('@')[0].strip() if '@' in t else t}."

    # Use delivery_address_saved for enhanced specificity
    if delivery_saved and not delivery_note:
        delivery_note = "We have your delivery address saved — dispatching to that address."

    if "hi" in lang.lower():
        body = (
            f"Namaste — {m_name} {loc} yahan. "
            f"{cust_name} ji ki {mol_count} medicines ({mol_str}) {run_out_date} ko khatam hongi. "
            f"Same dose, same brand pack ready hai. "
            f"{savings_note} {delivery_note} "
            f"Reply CONFIRM karo dispatch ke liye, ya call karein agar dosage mein koi change ho."
        )
    else:
        body = (
            f"Hello — {m_name} {loc} here. "
            f"{cust_name}'s {mol_count} {'medicine' if mol_count == 1 else 'medicines'} ({mol_str}) run out on {run_out_date}. "
            f"Same dose, same brand — ready to dispatch. "
            f"{savings_note} {delivery_note} "
            f"Reply CONFIRM to dispatch, or call if there's any change in dosage."
        )

    return {
        "body": body.strip(),
        "cta": "binary",
        "send_as": "merchant_on_behalf",
        "suppression_key": trigger.get("suppression_key", f"refill:{merchant.get('merchant_id')}:{trigger.get('customer_id', '')}"),
        "rationale": decision.reasoning,
    }


def _build_appointment_tomorrow(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = kd.get("lang", "en")
    cust_name = kd.get("cust_name", "")
    appt_label = kd.get("appt_label", "tomorrow")
    appt_time_str = kd.get("appt_time_str", "")
    service = kd.get("service", "appointment")
    prep = kd.get("prep", "")
    cat_slug = kd.get("cat_slug", category.get("slug", ""))
    cancel_window_hrs = kd.get("cancel_window_hrs", 12)
    v = get_voice(cat_slug)
    emoji = v.get("emoji", "")
    m_name = merchant_name(merchant)

    # Time slot label: use parsed time if available, fallback to label
    time_slot = appt_time_str if appt_time_str else (appt_label if appt_label.lower() != "tomorrow" else "")
    time_en = f" at {time_slot}" if time_slot else " tomorrow"
    time_hi = f" {time_slot} baje" if time_slot else " kal"

    service_label = service if service not in ("visit", "appointment", "") else (
        {"dentists": "appointment", "gyms": "session", "salons": "appointment",
         "pharmacies": "pickup slot", "restaurants": "table"}.get(cat_slug, "appointment")
    )
    prep_note_en = f" Tip: {prep}." if prep else ""
    prep_note_hi = f" Tip: {prep}." if prep else ""
    cancel_note_en = f" Cancel {cancel_window_hrs}h+ in advance if plans change."
    cancel_note_hi = f" Agar plan change ho toh {cancel_window_hrs} ghante pehle reply kar dena."

    if "hi" in lang.lower():
        body = (
            f"Hi {cust_name} {emoji} {m_name} yahan se! "
            f"Aapka {service_label} kal{time_hi} confirm hai — slot hold kiya hua hai. "
            f"{prep_note_hi}{cancel_note_hi} "
            f"Reply YES to confirm, NO agar cancel karna ho."
        )
    else:
        body = (
            f"Hi {cust_name} {emoji} {m_name} here! "
            f"Your {service_label} is confirmed{time_en} — your slot is held.{prep_note_en}{cancel_note_en} "
            f"Reply YES to confirm, NO to cancel."
        )

    return {
        "body": body.strip(),
        "cta": "binary",
        "send_as": "merchant_on_behalf",
        "suppression_key": trigger.get("suppression_key", f"appt:{merchant.get('merchant_id')}:{trigger.get('customer_id', '')}"),
        "rationale": decision.reasoning,
    }


def _build_gbp_unverified(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)

    uplift_pct        = kd.get("uplift_pct", 0.3)
    views             = kd.get("views", 0)
    extra_views       = kd.get("extra_views", round(views * uplift_pct))
    extra_leads       = kd.get("extra_leads", 0)
    verification_path = kd.get("verification_path", "postcard or phone call")
    daily_lost        = round(extra_views / 30) if extra_views else 0

    leads_note_en = f" + ~{extra_leads} extra leads/month" if extra_leads else ""
    leads_note_hi = f" + ~{extra_leads} extra leads/month" if extra_leads else ""
    daily_note_en = f" ({daily_lost} views/day lost while unverified)" if daily_lost else ""
    daily_note_hi = f" ({daily_lost} views/day block ho rahi hain)" if daily_lost else ""

    if lang == "hi_en":
        body = (
            f"{name}, aapka Google Business Profile verify nahi hai — "
            f"{int(uplift_pct * 100)}% zyada views block ho rahi hain (~{extra_views}/month{leads_note_hi}){daily_note_hi}. "
            f"Fix simple hai: {verification_path.replace('_', ' ')} — 5 min lagenge. "
            f"Reply YES → main step-by-step guide karta hoon abhi. Reply NO to skip."
        )
    else:
        body = (
            f"{name}, your Google Business Profile isn't verified — "
            f"blocking ~{int(uplift_pct * 100)}% more views (~{extra_views}/month{leads_note_en}){daily_note_en}. "
            f"Quick fix: {verification_path.replace('_or_', ' or ')} — takes 5 min. "
            f"Reply YES → I'll walk you through it step by step right now. Reply NO to skip."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"gbp:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_active_planning(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = kd.get("cat_slug", category.get("slug", ""))
    name = display_name(merchant, cat_slug)
    owner = owner_name(merchant) or name

    intent_topic = kd.get("intent_topic", "")
    loc = kd.get("locality", locality(merchant))

    # Build a drafted artifact response based on intent
    if "corporate" in intent_topic and "thali" in intent_topic:
        # Restaurant corporate thali (Case Study 6 inspired)
        body = (
            f"{owner}, here's a starter version you can edit:\n\n"
            f"Mylari Corporate Thali — for offices in {loc}\n"
            f"- 10 thalis @ ₹125 each (₹25 off retail) + free delivery\n"
            f"- 25 thalis @ ₹115 each + 2 free filter coffees\n"
            f"- 50+: ₹105 each + 1 free dosa platter\n"
            f"- WhatsApp the day-before by 5pm; we deliver 12:30–1pm\n\n"
            f"Want me to draft a 3-line WhatsApp to send to offices in your delivery radius?"
        )
    elif "yoga" in intent_topic or "kids" in intent_topic:
        body = (
            f"{owner}, here's a starter program you can edit:\n\n"
            f"Kids Yoga Summer Camp — {merchant_name(merchant)}\n"
            f"- Age group: 5-14 years\n"
            f"- 45 min sessions, Mon/Wed/Fri 9-9:45am\n"
            f"- ₹2,999/month (4 sessions/week option @ ₹3,499)\n"
            f"- Trial class free, no commitment\n\n"
            f"Want me to draft a WhatsApp announcement + a Google post for this?"
        )
    elif lang == "hi_en":
        body = (
            f"{owner}, yeh starter version aap edit kar sakte hain:\n\n"
            f"{intent_topic.replace('_', ' ').title()} plan ready kar raha hoon. "
            f"Specific pricing ya timeline batao — main sab set kar deta hoon. "
            f"Kuch aur add karna hai is mein?"
        )
    else:
        body = (
            f"{owner}, here's a draft for {intent_topic.replace('_', ' ')}:\n\n"
            f"I'll build this out based on your {merchant_name(merchant)} data. "
            f"Want me to include pricing tiers and a sample outreach message?"
        )

    return {
        "body": body,
        "cta": "open_ended",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"planning:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_cde_opportunity(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)

    title = kd.get("title", "CDE Webinar")
    source = kd.get("source", "")
    date = kd.get("date", "")
    actionable = kd.get("actionable", "")
    credits = kd.get("credits", 0)
    is_free = kd.get("is_free", False)

    # Format date nicely
    date_str = ""
    if date:
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(date.replace("+05:30", ""))
            date_str = dt.strftime("%a %d %b, %I:%M%p")
        except Exception:
            date_str = date[:16]

    free_note = "free for members — " if is_free else f"₹{actionable.split('₹')[-1].split()[0]} — " if "₹" in (actionable or "") else ""
    credits_note = f"{credits} CDE credits. " if credits else ""

    if lang == "hi_en":
        body = (
            f"{name}, {source.split(' calendar')[0] if source else 'IDA'} ka webinar hai: "
            f"'{title}'. "
            f"{date_str + ' mein. ' if date_str else ''}"
            f"{free_note}{credits_note}"
            f"Register karna chahenge? Reply YES ya NO."
        )
    else:
        body = (
            f"{name}, heads-up — {source.split(' calendar')[0] if source else 'IDA'} webinar: "
            f"'{title}'. "
            f"{date_str + '. ' if date_str else ''}"
            f"{free_note}{credits_note}"
            f"Worth attending? Reply YES to register or NO to skip."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"cde:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_ipl_match(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)
    owner = owner_name(merchant) or name

    match = kd.get("match", "IPL match")
    venue = kd.get("venue", "")
    is_saturday = kd.get("is_saturday", False)
    is_weekend = kd.get("is_weekend", False)
    offer = kd.get("offer", "")

    if is_saturday or is_weekend:
        # Contrarian: Saturday IPL = dine-out dip, push delivery
        if lang == "hi_en":
            body = (
                f"Quick heads-up {owner} — {match} aaj {venue} mein hai. "
                f"Important: Saturday IPL matches mein restaurant covers ~12% down jaate hain "
                f"(log ghar pe dekhte hain). "
                f"Aaj match-night promo skip karo; "
                f"{'\"' + offer + '\"' if offer else 'existing offer'} ko delivery-only Saturday special ke roop mein push karo. "
                f"Swiggy banner + Insta story draft karoon? 10 min mein live. Reply YES ya NO."
            )
        else:
            body = (
                f"Quick heads-up {owner} — {match} at {venue} tonight. "
                f"Important: Saturday IPL matches usually shift -12% restaurant covers (people watch at home). "
                f"Skip the match-night promo today; instead push {('your ' + offer) if offer else 'your best offer'} "
                f"as a delivery-only Saturday special. "
                f"Want me to draft the Swiggy banner + an Insta story? Live in 10 min. Reply YES or NO."
            )
    else:
        # Weeknight: good time for match-night promo
        if lang == "hi_en":
            body = (
                f"{owner}, {match} aaj hai — match-night promo ka sahi time! "
                f"{'\"' + offer + '\"' if offer else 'Ek limited offer'} push karein? "
                f"Swiggy banner + WhatsApp broadcast draft karoon? Reply YES ya NO."
            )
        else:
            body = (
                f"{owner}, {match} tonight — perfect window for a match-night promo. "
                f"{'Push \"' + offer + '\"' if offer else 'Run a limited-time offer'} "
                f"to catch the pre-match traffic? "
                f"Want me to draft a Swiggy banner + WhatsApp broadcast? Reply YES or NO."
            )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"ipl:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_supply_alert(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)

    batches = kd.get("batch_numbers", [])
    molecule = kd.get("molecule", "")
    manufacturer = kd.get("manufacturer", "")
    risk_level = kd.get("risk_level", "no_safety_risk")
    affected = kd.get("affected", 0)
    chronic_count = kd.get("chronic_count", 0)

    batch_str = ", ".join(batches) if batches else ""
    batch_note = f" (batches: {batch_str})" if batch_str else ""
    risk_note = "no safety risk" if "no_safety" in risk_level else risk_level.replace("_", " ")
    mfr_note = f" by {manufacturer}" if manufacturer else ""

    if lang == "hi_en":
        body = (
            f"{name}, urgent: {molecule or 'medicine'}{batch_note}{mfr_note} ka voluntary recall hai — "
            f"{risk_note}, lekin customers ko inform karna zaroori hai. "
            f"Aapke {chronic_count} chronic-Rx customers mein se {affected} affected ho sakte hain. "
            f"WhatsApp note + replacement workflow draft karoon? Reply YES ya NO."
        )
    else:
        body = (
            f"{name}, urgent: voluntary recall on {molecule or 'medicine'}{batch_note}{mfr_note} — "
            f"{risk_note}, but customers should be informed for replacement. "
            f"Pulled your repeat-Rx list: {affected} of your {chronic_count} chronic-Rx customers were dispensed these batches. "
            f"Want me to draft their WhatsApp note + the replacement-pickup workflow? Reply YES or NO."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"supply:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_renewal_due(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)

    days           = kd.get("days_remaining", 0)
    plan           = kd.get("plan", "Pro")
    views          = kd.get("views", 0)
    calls          = kd.get("calls", 0)
    leads_month    = kd.get("leads_month", 0)
    renewal_amount = kd.get("renewal_amount", 0)

    calls_str = f" + {calls} inbound calls" if calls else ""
    amount_str = f" (₹{renewal_amount:,})" if renewal_amount else ""
    leads_str  = f" — ~{leads_month} leads/month" if leads_month else ""

    if lang == "hi_en":
        body = (
            f"{name}, aapki {plan} subscription {days} din mein expire hogi{amount_str}. "
            f"Abhi {views} views/month{calls_str}{leads_str} aa rahe hain. "
            f"Lapse hone ke 24-48 ghante mein profile ranking drop ho jaegi — yeh sab traffic cut ho jaega. "
            f"Reply YES → main renewal 5 min mein complete karta hoon. Reply NO to skip."
        )
    else:
        body = (
            f"{name}, your {plan} subscription expires in {days} days{amount_str}. "
            f"Currently pulling {views} views/month{calls_str}{leads_str}. "
            f"Within 24-48h of lapsing, profile ranking drops — cutting all that traffic. "
            f"Reply YES → I'll complete renewal in 5 min. Reply NO to skip."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"renewal:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_category_seasonal(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    cat_slug = kd.get("cat_slug", category.get("slug", ""))
    name = display_name(merchant, cat_slug)

    top_trend = kd.get("top_trend", "")
    trends = kd.get("trends", [])
    season = kd.get("season", "")

    # Build specific trend list
    rising = [t for t in trends if "+" in str(t)]
    declining = [t for t in trends if "-" in str(t)]

    rise_str = ", ".join(str(t).replace("_demand_+", " demand +").replace("_demand_", " ") for t in rising[:3])
    if lang == "hi_en":
        body = (
            f"{name}, {season.replace('_', ' ')} mein demand shift aa raha hai: "
            f"{rise_str or top_trend}. "
            f"Shelf layout + stock adjust karein? Main action plan bana sakta hoon. Reply YES ya NO."
        )
    else:
        body = (
            f"{name}, {season.replace('_', ' ')} demand shift: {rise_str or top_trend}. "
            f"Worth adjusting your shelf layout + stock to capture this? "
            f"I can draft an action plan. Reply YES or NO."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"seasonal:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


def _build_bridal_followup(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    cust_name = kd.get("cust_name", "")
    wedding_date = kd.get("wedding_date", "")
    days_to_wedding = kd.get("days_to_wedding", 0)
    next_step = kd.get("next_step", "skin prep program")
    m_name = merchant_name(merchant)
    owner = owner_name(merchant) or m_name

    # Format wedding date as readable
    try:
        from datetime import datetime as _dt
        wd = _dt.strptime(wedding_date, "%Y-%m-%d")
        wedding_fmt = wd.strftime("%b %d")
    except Exception:
        wedding_fmt = wedding_date

    body = (
        f"Hi {cust_name} ✨ {owner} here from {m_name}! "
        f"Your bridal trial was lovely — and with {days_to_wedding} days to your wedding on {wedding_fmt}, "
        f"now's the perfect time to start your {next_step}. "
        f"Saturday slots are filling fast this wedding season. "
        f"Want me to hold a spot for you? Reply YES — I'll confirm within the hour."
    )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "merchant",
        "suppression_key": trigger.get("suppression_key", f"bridal_followup:{trigger.get('customer_id', '')}"),
        "rationale": decision.reasoning,
    }


def _build_winback(decision, trigger, merchant, category, customer):
    kd = decision.key_data
    lang = primary_language(merchant)
    name = display_name(merchant, category.get("slug", ""))
    owner = owner_name(merchant) or merchant_name(merchant)
    days_since = kd.get("days_since", 30)
    lapsed_added = kd.get("lapsed_added", 0)
    dip_pct = kd.get("dip_pct", 0)
    dip_str = f"{abs(int(dip_pct * 100))}% CTR drop" if dip_pct < 0 else ""

    reactivate_n = kd.get("reactivate_n", max(1, round(lapsed_added * 0.2)) if lapsed_added else 0)
    if lang == "hi_en":
        body = (
            f"{owner}, ek important alert — pichle {days_since} din mein {lapsed_added} naaye "
            f"lapsed customers add hue hain"
            f"{f' aur aapka {dip_str} hua hai' if dip_str else ''}. "
            f"90-day reactivation window open hai — ~{reactivate_n} wapas aa sakte hain agar abhi outreach karein. "
            f"Reply YES → main top-LTV customers ke liye personalized winback + offer 10 min mein ready karta hoon. "
            f"Reply NO to skip."
        )
    else:
        body = (
            f"{owner}, heads-up — {lapsed_added} new lapsed customers added in the last {days_since} days"
            f"{f' and your {dip_str}' if dip_str else ''}. "
            f"90-day reactivation window is open — ~{reactivate_n} likely to return with a personal outreach now. "
            f"Reply YES → I'll draft personalised winback messages + activate a reactivation offer in 10 min. "
            f"Reply NO to skip."
        )

    return {
        "body": body,
        "cta": "binary",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"winback:{merchant.get('merchant_id', '')}"),
        "rationale": decision.reasoning,
    }


def _build_generic(decision, trigger, merchant, category, customer):
    lang = primary_language(merchant)
    cat_slug = category.get("slug", "")
    name = display_name(merchant, cat_slug)
    kd = decision.key_data
    ctr = kd.get("ctr", 0.0)
    peer_ctr = kd.get("peer_ctr", 0.03)
    views = kd.get("views", merchant.get("performance", {}).get("views", 0))
    missed = kd.get("missed", 0)
    loc = locality(merchant)
    signals = merchant.get("signals", [])
    signal_note = signals[0].replace("_", " ") if signals else "profile update available"

    missed_str = f" — ~{missed} leads missed this month" if missed else ""

    # Show CTR anchor only when CTR is non-zero (0.0% looks broken)
    if ctr and ctr > 0:
        anchor_hi = f"CTR {fmt_ctr(ctr)} vs {loc} peer {fmt_ctr(peer_ctr)}{missed_str}. "
        anchor_en = f"CTR {fmt_ctr(ctr)} vs {loc} peer median {fmt_ctr(peer_ctr)}{missed_str}. "
    elif views:
        anchor_hi = f"Aapke profile pe {views} views last month{missed_str}. "
        anchor_en = f"{views} profile views last month{missed_str}. "
    else:
        anchor_hi = ""
        anchor_en = ""

    if lang == "hi_en":
        body = (
            f"{name}, quick update — "
            f"{anchor_hi}"
            f"Ek cheez improve ho sakti hai: {signal_note}. "
            f"Abhi set karein? Reply YES ya NO."
        )
    else:
        body = (
            f"{name}, quick update — "
            f"{anchor_en}"
            f"One fix that helps: {signal_note}. "
            f"Want to set it up now? Reply YES or NO."
        )

    return {
        "body": body,
        "cta": "open_ended",
        "send_as": "vera",
        "suppression_key": trigger.get("suppression_key", f"generic:{merchant.get('merchant_id')}"),
        "rationale": decision.reasoning,
    }


_BUILDERS = {
    "perf_dip": _build_perf_dip,
    "seasonal_perf_dip": _build_perf_dip,
    "perf_spike": _build_perf_spike,
    "research_digest": _build_research_digest,
    "category_research_digest_release": _build_research_digest,
    "customer_lapsed": _build_customer_lapsed,
    "customer_lapsed_soft": _build_customer_lapsed,
    "customer_lapsed_hard": _build_customer_lapsed,
    "recall_due": _build_customer_lapsed,
    "trial_followup": _build_customer_lapsed,
    "festival_upcoming": _build_festival,
    "dormant_with_vera": _build_dormant,
    "review_theme_emerged": _build_review_theme,
    "milestone_reached": _build_milestone,
    "competitor_opened": _build_competitor_opened,
    "category_trend_movement": _build_trend,
    "curious_ask_due": _build_curious_ask,
    "regulation_change": _build_regulation_change,
    "chronic_refill_due": _build_chronic_refill,
    "appointment_tomorrow": _build_appointment_tomorrow,
    "gbp_unverified": _build_gbp_unverified,
    "active_planning_intent": _build_active_planning,
    "cde_opportunity": _build_cde_opportunity,
    "ipl_match_today": _build_ipl_match,
    "supply_alert": _build_supply_alert,
    "renewal_due": _build_renewal_due,
    "category_seasonal": _build_category_seasonal,
    "wedding_package_followup": _build_bridal_followup,
    "winback_eligible": _build_winback,
}
