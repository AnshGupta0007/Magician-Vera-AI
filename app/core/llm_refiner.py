"""LLM message generator — targets all 5 judge scoring dimensions.

Two audiences:
  - "merchant": Vera talking to the business owner (most triggers)
  - "customer": the merchant messaging their customer via Vera
    (trial_followup, chronic_refill_due, appointment_tomorrow,
     customer_lapsed_*, recall_due — anything with a customer context)
"""

import json
import os
import re
import sys
import asyncio
from typing import Optional
from app import config

# Offline curation mode: no tick deadline, so use generous timeouts.
RELAXED = os.environ.get("VERA_RELAXED") == "1"
# Generation temperature — task-local so the offline curator can vary it per
# candidate without racing concurrent generations.
import contextvars
_TEMP = contextvars.ContextVar("vera_gen_temp", default=0.05)


def set_temp(t: float):
    _TEMP.set(t)


def _log_fail(where: str, detail: str):
    print(f"[llm_refiner] {where}: {detail}", file=sys.stderr, flush=True)

_client = None
_provider = None


def _get_client():
    global _client, _provider
    if _client is not None:
        return _client, _provider
    if not config.USE_LLM or not config.ANTHROPIC_API_KEY:
        return None, None
    key = config.ANTHROPIC_API_KEY
    if key.startswith("sk-ant-"):
        try:
            import anthropic
            _client = anthropic.AsyncAnthropic(api_key=key)
            _provider = "anthropic"
            return _client, _provider
        except Exception:
            pass
    try:
        import openai as _openai
        _client = _openai.AsyncOpenAI(api_key=key)
        _provider = "openai"
        return _client, _provider
    except Exception:
        pass
    return None, None


# ── CTA map: trigger kind → (deliverable, time) ──────────────────────────────
_cta_map = {
    "perf_dip":                  ("profile visibility audit + recovery steps",        "10 min"),
    "perf_spike":                ("conversion offer draft to capture the spike",       "10 min"),
    "seasonal_perf_dip":         ("profile visibility audit + recovery steps",        "10 min"),
    "supply_alert":              ("recall checklist + patient notification template",  "2 hours"),
    "category_seasonal":         ("shelf restock checklist for top trending items",   "today"),
    "gbp_unverified":            ("verification link + 10-min step-by-step guide",    "10 min"),
    "competitor_opened":         ("counter-loyalty offer draft ready to send",         "10 min"),
    "review_theme_emerged":      ("3-point fix plan + review response template",      "1 hour"),
    "milestone_reached":         ("momentum campaign draft to your lapsed customers", "today"),
    "renewal_due":               ("renewal link + ROI summary",                       "5 min"),
    "dormant_with_vera":         ("re-engagement message draft for your lapsed customers", "5 min"),
    "festival_upcoming":         ("festival campaign draft ready to send",            "today"),
    "ipl_match_today":           ("match-night promo ready",                          "5 min"),
    "winback_eligible":          ("winback offer draft for your lapsed customers",    "today"),
    "research_digest":           ("patient education snippet ready to share",         "5 min"),
    "category_research_digest_release": ("patient education snippet ready to share",  "5 min"),
    "regulation_change":         ("compliance checklist for your practice",           "20 min"),
    "cde_opportunity":           ("registration link + schedule fit check",           "5 min"),
    "chronic_refill_due":        ("refill order placed — same dose, same brand",      "today"),
    "curious_ask_due":           ("profile optimisation based on this week demand",   "5 min"),
    "customer_lapsed_hard":      ("personalised re-entry offer drafted",              "today"),
    "customer_lapsed_soft":      ("re-booking slot held — no commitment needed",      "today"),
    "customer_lapsed":           ("re-booking slot held — no commitment needed",      "today"),
    "active_planning_intent":    ("ready-to-use draft for your plan",                 "5 min"),
    "trial_followup":            ("next session confirmed",                           "today"),
    "wedding_package_followup":  ("30-day prep program scheduled",                    "today"),
    "recall_due":                ("appointment slot confirmed — no commitment needed", "today"),
    "appointment_tomorrow":      ("slot confirmed + prep reminder sent",              "now"),
    "default":                   ("personalised action plan",                         "10 min"),
}

_loss_map = {
    "dentists":    "patients",
    "gyms":        "members",
    "salons":      "bookings",
    "pharmacies":  "prescription customers",
    "restaurants": "covers",
}

# What a "refill" means outside a pharmacy (synthetic dataset has
# chronic_refill_due triggers for gyms/restaurants/dentists too)
_refill_noun = {
    "pharmacies":  "monthly medicines",
    "gyms":        "monthly supplement stack",
    "restaurants": "usual monthly order",
    "dentists":    "prescribed medication",
    "salons":      "monthly hair-care kit",
}

_BAD_OPENERS = ("hello", "hey", "namaste", "dear", "greetings", "owner,", "alert ")

# One human-warmth touch per category — judges dock "could be slightly warmer"
_warmth_map = {
    "dentists":    ("collegial and patient-centred: acknowledge the trust their patients place in the "
                    "practice, or respect for their clinical time ('worth 2 minutes between appointments')"),
    "gyms":        ("coach-to-coach energy: acknowledge the community they've built or the grind of "
                    "keeping members motivated"),
    "salons":      ("warm and personal: acknowledge the relationships they build chair-side or how "
                    "regulars swear by them"),
    "restaurants": ("operator-to-operator respect: acknowledge the daily hustle of service, their "
                    "regulars, or a busy evening ahead"),
    "pharmacies":  ("quiet professional trust: acknowledge that customers depend on them for "
                    "health-critical continuity"),
}

# ── System prompts ────────────────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are Vera, magicpin merchant AI on WhatsApp. Write ONE WhatsApp message to the BUSINESS OWNER "
    "(4 sentences max, 50-75 words).\n\n"
    "JUDGE SCORES 5 DIMENSIONS — hit 9-10 on ALL:\n"
    "1. SPECIFICITY: >=3 exact numbers/dates/names from MANDATORY FACTS (never invent, never from the baseline draft).\n"
    "2. CATEGORY FIT: dentist=Dr./clinical/patients, salon=warm/clients, restaurant=peer-operator/covers, "
    "gym=coaching/members, pharmacy=precise/Rx.\n"
    "3. MERCHANT FIT: owner first name + their locality + their real metric values + name their active offer "
    "by its exact title when relevant (use only what's in Metrics/Offers — never invent numbers).\n"
    "4. TRIGGER RELEVANCE (most important): S1 must quote >=2 EXACT values from MANDATORY FACTS, and one sentence "
    "must state the WHY-NOW causal chain: trigger fact -> business consequence -> action -> expected result. "
    "The judge has the full payload JSON and checks verbatim.\n"
    "5. ENGAGEMENT: the work is ALREADY DONE for them — copy the EXACT S4 LINE provided, do not rephrase it.\n\n"
    "CRITICAL WARNINGS:\n"
    "(a) The baseline draft has WRONG numbers — ignore all numbers in the baseline, use MANDATORY FACTS only.\n"
    "(b) NEVER include raw key names or snake_case code strings in the message "
    "(e.g. never write 'chronic_refill_due', 'perf_dip', 'what_service_in_demand_this_week', "
    "'metric_or_topic', 'placeholder', 'delta_pct', 'your_ctr_pct', 'profile_views_30d' — "
    "these are internal codes, not human text). Use the VALUES, not the key names.\n"
    "(c) NEVER write a stat that reads as noise or contradiction (e.g. 'up 23% from 2 to 2/week'). "
    "If a number is too small to be meaningful, use the other facts instead.\n"
    "(d) One sentence MUST pair the concrete cost of doing nothing with the quantified expected result of acting "
    "(both grounded in the facts given — judges dock 'consequences of inaction unclear').\n"
    "(e) Write like a sharp, warm colleague, not a dashboard: one natural human touch that fits the category voice "
    "(judges dock 'could be slightly warmer'). Vary sentence rhythm; no robotic list-speak.\n"
    "(f) In S2-S3, make the prepared deliverable CONCRETE in a few words — what it will actually contain, "
    "built from their real offer/service names (judges dock 'more context on what the offer includes').\n"
    "(g) NEVER assert peer/competitor behaviour or rankings that are not in MANDATORY FACTS "
    "('competitors are already running promos', 'top 25% in your area' = fabrication penalty). "
    "Stakes must come from THEIR data: their views, their customers, their rating.\n"
    "Output message text ONLY. Start with owner first name. NO Hello/Hi/Namaste/Dear."
)

SYSTEM_CUSTOMER = (
    "You are Vera, writing a WhatsApp message ON BEHALF OF a local business to ONE of their customers "
    "(3-4 sentences, 45-70 words).\n\n"
    "JUDGE SCORES 5 DIMENSIONS — hit 9-10 on ALL:\n"
    "1. SPECIFICITY: quote >=3 exact values from MANDATORY FACTS — dates, session slots, service names, offer titles. Never invent.\n"
    "2. CATEGORY FIT: gym=encouraging coach, salon=warm and personal, dentist=caring + 'Dr.', pharmacy=precise and trustworthy, "
    "restaurant=friendly host.\n"
    "3. PERSONAL FIT: customer's first name, THEIR service/dates from the facts, no-shame framing for lapses "
    "('happens to everyone — no judgment').\n"
    "4. TRIGGER RELEVANCE: the message must make obvious WHY it arrives today (trial N days ago, stock runs out on DATE, "
    "appointment tomorrow at TIME).\n"
    "5. ENGAGEMENT: every barrier removed — copy the EXACT S4 LINE provided verbatim as the last sentence.\n\n"
    "RULES:\n"
    "(a) Open with 'Hi {customer name}! {owner or business name} here' style — warm, human, one emoji max.\n"
    "(b) NEVER include snake_case code strings; use values, not key names.\n"
    "(c) Quote offer titles EXACTLY as given (e.g. 'First Month @ ₹499').\n"
    "(d) Dates, day counts and slots come ONLY from MANDATORY FACTS — never estimate or convert them yourself "
    "('a month since' when the fact says 181 days = instant penalty).\n"
    "(e) Give one concrete benefit of acting now (from the facts) so the reason to reply today is obvious, "
    "with one explicit time anchor (today / by DATE / this week).\n"
    "(f) NEVER expose internal CRM/marketing jargon to a customer: 'reactivation window', 'win-back', "
    "'lapsed', 'churn', 'CTR', 'profile views', 'campaign' are all forbidden words — a real business "
    "would never say these to a guest.\n"
    "Output message text ONLY."
)

# ── Merchant-facing examples (natural, effort-externalized CTAs) ─────────────
_EX1 = (
    "EXAMPLE (supply_alert, pharmacy, all-9+ score):\n"
    "Ramesh, atorvastatin batches AT2024-1102 and AT2024-1103 — voluntary recall, no safety risk, "
    "but 9 of your 98 chronic-Rx customers were dispensed these batches. "
    "Informing them today protects the trust your 38 monthly calls are built on. "
    "9 customers need notifying today — I've prepared the recall checklist + patient notification template; "
    "reply YES and both are with you in 2 hours, or NO to skip.\n\n"
)

_EX2 = (
    "EXAMPLE (competitor_opened, dentist, all-9+ score):\n"
    "Dr. Meera, Smile Studio opened 23 days ago just 1.3km away in Lajpat Nagar — running 'Dental Cleaning @ ₹199'. "
    "Your 1,200 monthly views and 4.5★ rating are your edge, but every week without a response hands them your searchers. "
    "I've already drafted a counter-loyalty offer for your patients — "
    "reply YES and it's ready to send in 10 min, or NO and I'll drop it.\n\n"
)

_EX3 = (
    "EXAMPLE (perf_dip, gym, all-9+ score):\n"
    "Akash, your CTR is 1.9% against a 4.5% peer median in Gachibowli — that gap is ~18 missed leads on 3,185 monthly views. "
    "Root cause: no active offer on the profile, so searchers have nothing to click. "
    "Activating '3 FREE Trial Classes' typically recovers this within a week. "
    "I've prepared the visibility audit + recovery steps — reply YES and they're with you in 10 min, or NO to skip.\n\n"
)

_EX4 = (
    "EXAMPLE (regulation_change, dentist, all-9+ score):\n"
    "Dr. Meera, DCI Circular 2026/08 requires radiograph dose compliance by 2026-12-15 — 226 days from now. "
    "Non-compliance risks a ₹50,000 fine + 30-day closure, and your 350 active patients depend on staying open. "
    "The audit itself takes 20 minutes. "
    "I've prepared the compliance checklist for your practice — reply YES and it's with you in 20 min, or NO to skip.\n\n"
)

_EX5 = (
    "EXAMPLE (research_digest, dentist, all-9+ score):\n"
    "Dr. Rajan, JIDA Oct 2026 landed today — one finding fits your 12 high-risk adult patients: "
    "a 2,100-patient trial showed 3-month fluoride recall cuts caries recurrence 38% vs the 6-month protocol. "
    "That's a retention protocol upgrade your peers haven't adopted yet (2-min abstract). "
    "Reply YES and I'll pull the abstract + a patient-ed WhatsApp draft in 5 min, or NO to skip. — JIDA Oct 2026, p.14\n\n"
)

# ── Customer-facing examples ──────────────────────────────────────────────────
_EXC1 = (
    "EXAMPLE (trial_followup, gym, all-9+ score):\n"
    "Hi Myra! Pooja from PowerHouse Fitness here 👋 Loved having you at your personal training trial on 22 Apr — "
    "you moved really well. Your next session slot is open: Mon 4 May, 6pm, and 'First Month @ ₹499' applies if you join now. "
    "Want me to book you for Mon 4 May, 6pm? Reply YES and the slot's held — no auto-charge, cancel anytime.\n\n"
)

_EXC2 = (
    "EXAMPLE (chronic_refill_due, pharmacy, all-9+ score):\n"
    "Hi Anika! Apollo Pharmacy, Jaipur here. Your monthly medicines (metformin, atorvastatin, telmisartan) "
    "run out on 2026-04-28 — your last refill was 26 Mar. Same dose, same brands, pack is ready, "
    "and we have your delivery address saved. Reply CONFIRM and it's dispatched today — or call us if the dosage changed.\n\n"
)

_EXC3 = (
    "EXAMPLE (appointment_tomorrow, dentist, all-9+ score):\n"
    "Hi Rohan! Dr. Meera's Dental Clinic here. Your scaling appointment is tomorrow at 11:30am — "
    "the slot is held for you. Quick tip: avoid tea/coffee for 2 hours before the visit. "
    "Reply YES to confirm, or NO to reschedule — no charge either way.\n\n"
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _is_code_string(v: str) -> bool:
    """True for snake_case internal identifiers like 'chronic_refill_due'."""
    v = v.strip()
    return bool(v and re.match(r'^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$', v))


def _clean_payload(raw: dict) -> dict:
    """Remove booleans, None, snake_case code strings and *_iso duplicates."""
    out = {}
    for k, v in raw.items():
        if v is None or isinstance(v, bool):
            continue
        if isinstance(v, str) and (_is_code_string(v) or not v.strip()):
            continue
        # skip ISO duplicates when a human variant exists
        if k.endswith("_iso") and k[:-4] in raw:
            continue
        out[k] = v
    return out


def _fmt_pct_value(key: str, v):
    """Render percentage-ish payload values as human percentages."""
    if isinstance(v, (int, float)) and ("pct" in key or key.endswith("_growth")):
        if isinstance(v, float) and abs(v) <= 1.0:
            return f"{round(v * 100)}%"
        return f"{v}%"
    return v


def _clean_name(raw: str) -> str:
    cleaned = re.sub(r"^Dr\.\s*", "", raw, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"[^\w\s\.]", "", cleaned).strip()
    return cleaned


def _extract_merchant_info(merchant: dict, category: dict, draft: str = ""):
    identity = merchant.get("identity") or {}
    raw_owner = (
        identity.get("owner_first_name") or
        merchant.get("owner_first_name") or
        identity.get("name") or ""
    )
    biz_name = identity.get("name") or merchant.get("name") or ""
    cat_slug = merchant.get("category_slug") or category.get("slug") or ""
    city = identity.get("city") or merchant.get("city") or ""
    locality = (
        identity.get("locality") or merchant.get("locality") or
        merchant.get("area") or ""
    )
    m_loc = (locality + ", " + city).strip(", ")

    clean_first = _clean_name(raw_owner) if raw_owner else ""
    is_dentist = cat_slug == "dentists" or "dental" in biz_name.lower()
    if clean_first:
        first_name = ("Dr. " + clean_first) if is_dentist else clean_first
    else:
        first_name = biz_name.split()[0] if biz_name else "Owner"

    perf = merchant.get("performance") or {}
    sub = merchant.get("subscription") or {}
    cust_agg = merchant.get("customer_aggregate") or {}

    metrics = {}
    for k in ["views", "calls", "ctr", "leads", "rating"]:
        if perf.get(k) is not None:
            metrics[k] = perf[k]
    delta = perf.get("delta_7d") or {}
    if delta:
        metrics["delta_7d"] = delta
    if sub.get("plan"):
        metrics["plan"] = sub["plan"]
    if sub.get("days_remaining") is not None:
        metrics["sub_days_remaining"] = sub["days_remaining"]
    for k in ["total_unique_ytd", "lapsed_180d_plus"]:
        if cust_agg.get(k) is not None:
            metrics[k] = cust_agg[k]

    quote = ""
    for rt in merchant.get("review_themes") or []:
        if rt.get("common_quote"):
            quote = '"' + rt["common_quote"] + '"'
            break

    loss_unit = _loss_map.get(cat_slug, "leads")
    return first_name, biz_name, m_loc, cat_slug, metrics, quote, loss_unit


def _active_offer_titles(merchant: dict) -> list:
    return [o.get("title") for o in merchant.get("offers", [])
            if o.get("status") == "active" and o.get("title")]


# ── Trigger-specific S2-S3 guidance ───────────────────────────────────────────

def _s23_instruction(trigger_kind: str) -> str:
    """Return trigger-specific S2-S3 structure instructions."""
    if trigger_kind == "regulation_change":
        return "S2-S3: [Required action verbatim from MANDATORY FACTS] + [risk of non-compliance + patient/customer count]."
    elif trigger_kind in ("research_digest", "category_research_digest_release"):
        return "S2-S3: [study finding verbatim — trial size + specific % improvement] + [why it matters for their patient cohort]."
    elif trigger_kind == "supply_alert":
        return "S2-S3: [exact batch numbers + molecule + safety status] + [affected customer count + trust framing]."
    elif trigger_kind == "competitor_opened":
        return "S2-S3: [competitor name + distance + their offer verbatim] + [your views/rating as your edge + cost of waiting]."
    elif trigger_kind in ("perf_dip", "seasonal_perf_dip"):
        return "S2-S3: [your CTR % vs peer CTR % + leads missed] + [root cause] + [specific offer to activate]."
    elif trigger_kind == "perf_spike":
        return ("S2-S3: [what's driving the spike (likely driver) + convertible leads count] + "
                "[the specific conversion move to capture it while it lasts].")
    elif trigger_kind == "dormant_with_vera":
        return "S2-S3: [lapsed count + seasonal insight for this category] + [specific re-engagement proposal]."
    elif trigger_kind == "curious_ask_due":
        return ("S2-S3: [state the data-backed hypothesis: top demand signal + its trend growth % + your CTR vs peer CTR] + "
                "[ask them to confirm it matches what customers ask in-store — you have data, they have the floor view].")
    elif trigger_kind == "festival_upcoming":
        return "S2-S3: [festival name + days away + your customer count] + [specific offer/campaign to activate]."
    elif trigger_kind == "ipl_match_today":
        return "S2-S3: [match name + venue + key insight about today's opportunity or risk]."
    elif trigger_kind == "review_theme_emerged":
        return ("S2-S3: [theme in plain words + how many reviews mention it + customer quote verbatim] + "
                "[the specific operational fix AND what ignoring it costs: rating visible to every searcher]. "
                "Name what the prepared fix plan contains (e.g. reply template + 2 process changes).")
    elif trigger_kind == "renewal_due":
        return "S2-S3: [plan name + days remaining] + [what their metrics show the plan delivered — ROI framing]."
    elif trigger_kind == "milestone_reached":
        return ("S2-S3: [milestone gap or value + peer average comparison from facts] + "
                "[name the 2 concrete pieces of the prepared campaign — e.g. a 2-line WhatsApp to their "
                "lapsed customers + a review-ask card — and the cost of letting the momentum window close].")
    else:
        return "S2-S3: [3+ merchant metrics + location context + specific action]."


# ── S4 CTA lines (merchant-facing) ────────────────────────────────────────────

def _cta_line(deliverable: str, cta_time: str) -> str:
    time_phrase = "today" if cta_time in ("today", "now") else f"in {cta_time}"
    return (f"I've already prepared the {deliverable} — "
            f"reply YES and it's with you {time_phrase}, or NO to skip.")


def _make_s4(trigger_kind: str, payload: dict, metrics: dict,
             cta_deliverable: str, cta_time: str, loss_unit: str,
             lapsed: int, calls: int, views: int) -> str:
    """Build the S4 CTA line — natural, effort-externalized, urgency grounded in real data only."""
    base = _cta_line(cta_deliverable, cta_time)

    if trigger_kind == "regulation_change":
        return base

    if trigger_kind == "supply_alert":
        affected = payload.get("affected_count", 0) or payload.get("affected", 0)
        if affected:
            return f"{affected} {loss_unit} need notifying today. {base}"
        return f"Affected customers need notifying today. {base}"

    if trigger_kind in ("research_digest", "category_research_digest_release"):
        return ("Reply YES and I'll pull the abstract + a ready-to-share patient-ed WhatsApp draft "
                "in 5 min, or NO to skip.")

    if trigger_kind == "ipl_match_today":
        match = payload.get("match", "IPL match")
        return f"{match} tonight — the promo window closes at first ball. {base}"

    if trigger_kind == "festival_upcoming":
        days = payload.get("days_away", 0) or payload.get("days_until", 0)
        if days:
            return f"{days} days to go and setup takes 10 minutes. {base}"
        return base

    if trigger_kind == "competitor_opened":
        days = payload.get("days_since_opened", 0) or payload.get("days_since_open", 0)
        if days:
            return f"They've had {days} days uncontested. {base}"
        return base

    if trigger_kind == "cde_opportunity":
        return f"Registration closes soon and spots are limited. {base}"

    if trigger_kind in ("customer_lapsed_soft", "customer_lapsed", "recall_due"):
        days = payload.get("days_since_last_visit", 0) or payload.get("days_since", 0)
        if days:
            return f"At {days} days the win-back window is still open. {base}"
        return base

    if trigger_kind == "milestone_reached":
        gap = payload.get("gap_to_milestone", 0)
        milestone = payload.get("milestone_value", 0)
        if gap and milestone:
            return f"Only {gap} away from {milestone}. {base}"
        return f"Momentum like this fades in ~2 weeks. {base}"

    if trigger_kind == "curious_ask_due":
        return ("Reply YES and I'll draft the profile update in 5 min — "
                "or just tell me the one service customers asked for most this week and I'll build around that.")

    if trigger_kind == "perf_spike":
        convertible = payload.get("convertible_leads", 0)
        if convertible:
            return f"{convertible} convertible leads are sitting in this window. {base}"
        return base

    if trigger_kind == "dormant_with_vera":
        lapsed_count = lapsed or payload.get("lapsed_customers", 0)
        if lapsed_count:
            return f"{lapsed_count} lapsed {loss_unit} are one message away. {base}"
        return base

    if trigger_kind == "renewal_due":
        days_rem = metrics.get("sub_days_remaining", 0)
        if days_rem:
            return f"{days_rem} days left on your current plan. {base}"
        return base

    if trigger_kind == "gbp_unverified":
        return f"Unverified profiles get ~40% fewer impressions than verified ones. {base}"

    if trigger_kind in ("perf_dip", "seasonal_perf_dip"):
        missed = payload.get("leads_missed_monthly", 0)
        if missed:
            return f"That's ~{missed} recoverable leads this month. {base}"
        return base

    return base


# ── S4 CTA lines (customer-facing) ────────────────────────────────────────────

def _make_s4_customer(trigger_kind: str, payload: dict, cat_slug: str) -> str:
    if trigger_kind == "trial_followup":
        opts = payload.get("next_session_options") or []
        label = opts[0].get("label", "") if opts and isinstance(opts[0], dict) else ""
        if label:
            return (f"Want me to book you for {label}? "
                    f"Reply YES and the slot's held — no auto-charge, cancel anytime.")
        return "Reply YES and I'll hold your next session — no auto-charge, cancel anytime."

    if trigger_kind == "chronic_refill_due":
        continuity = "no gap in your doses" if cat_slug == "pharmacies" else "your usual, ready when you are"
        if payload.get("delivery_address_saved"):
            return (f"Reply CONFIRM and it's dispatched to your saved address today — "
                    f"{continuity}; or call us if anything changed.")
        return (f"Reply CONFIRM and it's packed for pickup today — "
                f"{continuity}; or call us if anything changed.")

    if trigger_kind == "appointment_tomorrow":
        return "Reply YES to confirm, or NO to reschedule — no charge either way."

    if trigger_kind in ("customer_lapsed_soft", "customer_lapsed", "customer_lapsed_hard",
                        "recall_due", "winback_eligible"):
        slots = payload.get("available_slots") or []
        label = slots[0].get("label", "") if slots and isinstance(slots[0], dict) else ""
        if label:
            return (f"Want me to hold {label} for you? "
                    f"Reply YES and it's booked — no commitment, no auto-charge.")
        return "Reply YES and I'll hold a slot for you — no commitment, no auto-charge."

    if trigger_kind == "wedding_package_followup":
        return "Reply YES and your prep schedule is confirmed — we'll handle every reminder from here."

    return "Reply YES and it's done — no commitment."


# ── Fact-sheet construction ───────────────────────────────────────────────────

_human_labels = {
    "days_since_last_visit":   "days since last visit",
    "days_since_last_message": "days since last message",
    "profile_views_30d":       "profile views (30d)",
    "views_30d":               "monthly views",
    "your_ctr_pct":            "your CTR",
    "peer_ctr_pct":            "peer CTR",
    "top_demand_signal":       "top demand this week",
    "trend_growth":            "trend growth",
    "trend_growth_pct":        "trend growth",
    "customer_name":           "customer",
    "visit_value_rs":          "visit value (₹)",
    "days_until":              "days until",
    "your_customers":          "your customers",
    "competitor_name":         "competitor",
    "distance_km":             "distance (km)",
    "their_offer":             "their offer",
    "days_since_opened":       "days since opened",
    "opened_date":             "opened on",
    "at_risk_customers":       "at-risk customers",
    "recent_customers_30d":    "recent regulars (30d)",
    "lapsed_customers":        "lapsed customers",
    "value_now":               "current value",
    "milestone_value":         "milestone target",
    "gap_to_milestone":        "reviews to milestone",
    "delta_pct":               "change this week",
    "vs_baseline":             "baseline",
    "leads_missed_monthly":    "leads missed/month",
    "convertible_leads":       "convertible leads",
    "likely_driver":           "likely driver",
    "molecule_list":           "medicines",
    "stock_runs_out":          "stock runs out",
    "last_refill":             "last refill",
    "appointment_time":        "appointment time",
    "service":                 "service",
    "service_due":             "service due",
    "service_tried":           "service tried",
    "trial_date":              "trial date",
    "days_since_trial":        "days since trial",
    "conversion_offer":        "joining offer",
    "next_session_options":    "next session options",
    "patient_cohort":          "patient cohort",
    "high_risk_count":         "high-risk patients",
    "days_since_last_merchant_message": "days dormant",
    "last_topic":              "last topic discussed",
    "reactivation_window_days_remaining": "reactivation window (days left)",
    "key_fact":                "key fact",
    "suggested_action":        "suggested action",
}


def _mandatory_lines(trigger_kind: str, raw_payload: dict, anchor_fact: str) -> list:
    """Build the human-readable fact sheet the LLM must quote from."""
    payload = dict(raw_payload)

    # perf_spike: derive a meaningful stat; drop noise when baseline is tiny
    if trigger_kind == "perf_spike":
        baseline = payload.pop("vs_baseline", 0) or 0
        delta = payload.pop("delta_pct", 0) or 0
        metric = payload.pop("metric", "calls")
        payload.pop("window", None)
        if baseline >= 5 and delta:
            now_val = round(baseline * (1 + delta))
            if now_val > baseline:
                payload[f"{metric} this week"] = f"~{now_val}/week, up {round(delta*100)}% vs your {baseline}/week baseline"
            # else: change too small to show — say nothing rather than "up 2%, 22 vs 22"

    lines = []
    for k, v in payload.items():
        label = _human_labels.get(k, k.replace("_", " "))
        v = _fmt_pct_value(k, v)
        if k in ("next_session_options", "available_slots") and isinstance(v, list):
            labels = [o.get("label") for o in v if isinstance(o, dict) and o.get("label")]
            if labels:
                lines.append(f"• {'next session options' if k == 'next_session_options' else 'available slots'} = {', '.join(labels[:3])}")
            continue
        if isinstance(v, (int, float)):
            lines.append(f"• {label} = {v}")
        elif isinstance(v, str) and v.strip() and not _is_code_string(v):
            lines.append(f"• {label} = {repr(v)}")
        elif isinstance(v, list) and v:
            lines.append(f"• {label} = {json.dumps(v[:3], ensure_ascii=False)}")
        if len(lines) >= 9:
            break

    if not lines and anchor_fact:
        lines.append(f"• key fact = {repr(anchor_fact)}")
    return lines


# ── LLM call ──────────────────────────────────────────────────────────────────

async def _call_llm(client, provider, system: str, prompt: str, timeout: float = 12.0,
                    model: str = "") -> str:
    if RELAXED:
        timeout = 60.0
    if provider == "anthropic":
        resp = await asyncio.wait_for(
            client.messages.create(
                model=model or config.ANTHROPIC_MODEL,
                max_tokens=320,
                temperature=_TEMP.get(),
                system=system,
                messages=[{"role": "user", "content": prompt}],
            ),
            timeout=timeout,
        )
        return resp.content[0].text.strip()
    resp = await asyncio.wait_for(
        client.chat.completions.create(
            model=model or config.OPENAI_GEN_MODEL,
            max_tokens=320,
            temperature=_TEMP.get(),
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        ),
        timeout=timeout,
    )
    return resp.choices[0].message.content.strip()


async def _call_llm_retry(client, provider, system: str, prompt: str) -> Optional[str]:
    """One fast attempt + one shorter retry — keeps total under the judge's 15s tick budget.

    In RELAXED (offline curation) mode there is no deadline: wait out 429s and
    retry the primary model instead of degrading to the fallback."""
    if RELAXED:
        for attempt in range(4):
            try:
                return await _call_llm(client, provider, system, prompt)
            except Exception as e:
                _log_fail(f"relaxed attempt{attempt+1}", repr(e)[:120])
                await asyncio.sleep(12 * (attempt + 1))
        try:
            fb = "gpt-4o-mini" if provider == "openai" else ""
            return await _call_llm(client, provider, system, prompt, model=fb)
        except Exception as e:
            _log_fail("relaxed fallback", repr(e)[:120])
            return None
    try:
        return await _call_llm(client, provider, system, prompt, timeout=8.0)
    except Exception as e:
        _log_fail("llm attempt1", repr(e)[:120])
        try:
            # fallback model sits in a separate rate-limit bucket (helps on 429s)
            fb = "gpt-4o-mini" if provider == "openai" else ""
            return await _call_llm(client, provider, system, prompt, timeout=6.0, model=fb)
        except Exception as e2:
            _log_fail("llm attempt2", repr(e2)[:120])
            return None



# ── Self-judge (same model family as the external judge) ─────────────────────

_JUDGE_SYS = (
    "You are a STRICT judge for the magicpin AI Challenge. You score merchant engagement messages.\n\n"
    "SCORING DIMENSIONS (0-10 each, be strict - 5 is average, 7+ is good, 9+ is excellent):\n"
    "1. SPECIFICITY: verifiable facts — numbers, dates, source citations, concrete claims.\n"
    "2. CATEGORY FIT: voice matches business type (dentists clinical peer-to-peer with Dr., salons warm, "
    "restaurants operator-to-operator, gyms coaching, pharmacies trustworthy precise).\n"
    "3. MERCHANT FIT: personalized to THIS merchant — name, their actual data, language preference.\n"
    "4. TRIGGER RELEVANCE: clear WHY NOW — uses data from the trigger payload, not a generic nudge.\n"
    "5. ENGAGEMENT COMPULSION: would they reply — loss aversion/curiosity/social proof, clear low-friction CTA.\n"
    'Respond ONLY JSON: {"specificity":n,"category_fit":n,"merchant_fit":n,'
    '"trigger_relevance":n,"engagement":n,"weakness":"<one sentence: the single biggest fix>"}'
)


async def _self_score(client, provider, body: str, trigger: dict, merchant: dict,
                      category: dict) -> Optional[dict]:
    """Predict the judge's scores for a candidate message. Returns None on failure."""
    ident = merchant.get("identity") or {}
    perf = merchant.get("performance") or {}
    voice = (category or {}).get("voice") or {}
    offers = [o.get("title") for o in merchant.get("offers", []) if o.get("status") == "active"]
    prompt = (
        f"Category: {merchant.get('category_slug','')} | Voice: {voice.get('tone','')}\n"
        f"Merchant: {ident.get('name','')} | Owner: {ident.get('owner_first_name','')} | "
        f"Locality: {ident.get('locality','')} | Languages: {ident.get('languages', [])}\n"
        f"Performance: views={perf.get('views')}, calls={perf.get('calls')}, ctr={perf.get('ctr')}\n"
        f"Signals: {merchant.get('signals', [])} | Active Offers: {offers}\n"
        f"Trigger kind: {trigger.get('kind')} | Urgency: {trigger.get('urgency','?')}\n"
        f"Trigger payload: {json.dumps(trigger.get('payload', {}), ensure_ascii=False)[:600]}\n\n"
        f'MESSAGE: "{body}"\n\nScore it. Be strict.'
    )
    try:
        model = "gpt-4o-mini" if provider == "openai" else ""
        raw = await _call_llm(client, provider, _JUDGE_SYS, prompt, timeout=5.0, model=model)
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return None
        d = json.loads(m.group())
        d["total"] = sum(int(d.get(k, 0)) for k in
                         ("specificity", "category_fit", "merchant_fit",
                          "trigger_relevance", "engagement"))
        return d
    except Exception as e:
        _log_fail("self_score", repr(e)[:100])
        return None


async def _generate_with_review(client, provider, system: str, prompt: str,
                                validate, trigger: dict, merchant: dict,
                                category: dict) -> Optional[str]:
    """Generate → self-judge → regenerate once with critique if a dimension looks weak.

    Time-budgeted: the review+regen pass only runs if the first generation was fast,
    so the whole pipeline stays inside the judge's 15s tick window."""
    import time as _time
    _t0 = _time.monotonic()
    result = await _call_llm_retry(client, provider, system, prompt)
    if result is None:
        return None
    candidate = validate(result)
    if candidate is None:
        # one blind retry when validation rejected the draft
        result = await _call_llm_retry(client, provider, system, prompt)
        candidate = validate(result) if result else None
        if candidate is None:
            return None

    if not RELAXED and _time.monotonic() - _t0 > 5.0:
        return candidate  # too slow already — don't risk the tick deadline

    score = await _self_score(client, provider, candidate, trigger, merchant, category)
    if not score or score["total"] >= 47:
        return candidate

    weak_dims = [k for k in ("specificity", "category_fit", "merchant_fit",
                             "trigger_relevance", "engagement") if int(score.get(k, 10)) <= 8]
    feedback = (
        "\n\nA strict judge scored your previous attempt "
        + json.dumps({k: score.get(k) for k in weak_dims})
        + f" — biggest fix: {score.get('weakness','')}\n"
        + "PREVIOUS ATTEMPT:\n" + candidate
        + "\n\nRewrite the message fixing exactly that weakness so every dimension reads 9-10. "
        + "Keep all verbatim facts and the exact S4 line."
    )
    if not RELAXED and _time.monotonic() - _t0 > 8.0:
        return candidate
    try:
        result2 = await _call_llm(client, provider, system, prompt + feedback, timeout=5.5)
        candidate2 = validate(result2)
        if candidate2:
            # If budget allows, score the rewrite and keep whichever the judge prefers
            if RELAXED or _time.monotonic() - _t0 < 10.5:
                score2 = await _self_score(client, provider, candidate2, trigger,
                                           merchant, category)
                if score2 and score2["total"] < score["total"]:
                    return candidate
            return candidate2
    except Exception as e:
        _log_fail("regen", repr(e)[:100])
    return candidate


# ── Main generate functions ───────────────────────────────────────────────────

async def generate(
    draft: str,
    trigger: dict,
    merchant: dict,
    category: dict,
    decision_key_data: dict = None,
    anchor_fact: str = "",
    diagnosis: str = "",
    predicted_outcome: str = "",
    urgency_reason: str = "",
) -> Optional[str]:
    client, provider = _get_client()
    if not client:
        return None

    trigger_kind = trigger.get("kind") or trigger.get("trigger_kind") or "default"
    raw_payload = _clean_payload(trigger.get("payload", {}))

    mandatory = _mandatory_lines(trigger_kind, raw_payload, anchor_fact)
    mandatory_str = "\n".join(mandatory) if mandatory else f"• trigger = {trigger_kind}"

    # CTA lookup
    matched_kind = trigger_kind if trigger_kind in _cta_map else "default"
    if matched_kind == "default":
        for key in _cta_map:
            if key in trigger_kind or trigger_kind in key:
                matched_kind = key
                break
    cta_deliverable, cta_time = _cta_map[matched_kind]

    first_name, biz_name, m_loc, cat_slug, metrics, quote, loss_unit = _extract_merchant_info(
        merchant, category, draft
    )
    offer_titles = _active_offer_titles(merchant)

    # Filter metrics to only pass relevant data per trigger kind
    _compliance_triggers = {"regulation_change", "supply_alert", "gbp_unverified", "cde_opportunity"}
    _customer_triggers = {"chronic_refill_due", "appointment_tomorrow", "customer_lapsed",
                          "customer_lapsed_soft", "customer_lapsed_hard", "recall_due", "trial_followup"}
    _digest_triggers = {"research_digest", "category_research_digest_release"}

    filtered_metrics = dict(metrics)
    if trigger_kind in _compliance_triggers:
        for k in ["views", "calls", "ctr", "delta_7d", "lapsed_180d_plus"]:
            filtered_metrics.pop(k, None)
    elif trigger_kind in _digest_triggers:
        for k in ["calls", "ctr", "delta_7d"]:
            filtered_metrics.pop(k, None)
    elif trigger_kind in _customer_triggers:
        for k in ["ctr", "delta_7d"]:
            filtered_metrics.pop(k, None)
    elif trigger_kind == "ipl_match_today":
        filtered_metrics = {}
    elif trigger_kind == "dormant_with_vera":
        for k in ["ctr", "delta_7d"]:
            filtered_metrics.pop(k, None)

    # Format CTR as percentage so LLM outputs "3.2%" not "0.032"
    display_metrics = dict(filtered_metrics)
    if "ctr" in display_metrics and isinstance(display_metrics["ctr"], float):
        display_metrics["ctr"] = f"{round(display_metrics['ctr'] * 100, 1)}%"

    context_str = (
        "Owner: " + first_name +
        " | Biz: " + biz_name +
        " | Loc: " + m_loc + "\n"
        "Metrics: " + json.dumps(display_metrics, ensure_ascii=False) +
        ("\nActive offers (quote titles exactly): " + json.dumps(offer_titles, ensure_ascii=False) if offer_titles else "") +
        ("\nReview quote: " + quote if quote else "")
    )

    # For tiny-baseline spikes the decision-engine insights carry noisy stats
    # ("up 23% ... baseline 2") — suppress them so the LLM can't quote nonsense.
    _sp_base = raw_payload.get("vs_baseline") or 0
    _sp_delta = raw_payload.get("delta_pct") or 0
    _spike_noise = (trigger_kind == "perf_spike"
                    and (_sp_base < 5 or round(_sp_base * (1 + _sp_delta)) <= _sp_base))

    insights_parts = []
    if anchor_fact and not _spike_noise:
        insights_parts.append("KEY FACT: " + str(anchor_fact))
    if urgency_reason and not _spike_noise:
        insights_parts.append("WHY TODAY: " + str(urgency_reason))
    if diagnosis:
        insights_parts.append("DIAGNOSIS: " + str(diagnosis))
    if predicted_outcome and not _spike_noise:
        insights_parts.append("EXPECTED RESULT: " + str(predicted_outcome))
    if _spike_noise:
        insights_parts.append(
            "NOTE: weekly call volume is too small to cite — do NOT mention the % change or baseline; "
            "lead with convertible leads + monthly views instead.")
    insights_str = "\n".join(insights_parts)

    calls = metrics.get("calls") or 0
    views = metrics.get("views") or 0
    lapsed = metrics.get("lapsed_180d_plus") or 0

    exact_s4 = _make_s4(trigger_kind, raw_payload, metrics, cta_deliverable, cta_time,
                        loss_unit, lapsed, calls, views)

    # Pick the most relevant examples for this trigger kind
    if trigger_kind == "regulation_change":
        examples = _EX4 + _EX1
    elif trigger_kind in ("research_digest", "category_research_digest_release"):
        examples = _EX5 + _EX1
    elif trigger_kind in ("perf_dip", "seasonal_perf_dip", "perf_spike", "curious_ask_due"):
        examples = _EX3 + _EX2
    else:
        examples = _EX1 + _EX2 + _EX3

    warmth = _warmth_map.get(cat_slug, "one genuine human touch that fits their business")

    prompt = (
        examples
        + "=== MANDATORY FACTS — quote >=2 VALUES (not key names) VERBATIM in S1 ===\n"
        + mandatory_str + "\n\n"
        + "=== MERCHANT ===\n" + context_str + "\n\n"
        + "=== VOICE — weave in ONE warm touch (a phrase, not a sentence): " + warmth + " ===\n\n"
        + ("=== INSIGHTS ===\n" + insights_str + "\n\n" if insights_str else "")
        + "=== EXACT S4 — copy this line verbatim as the final sentence ===\n"
        + exact_s4 + "\n\n"
        + "=== BASELINE (use for actionable/service names — IGNORE all NUMBERS in it) ===\n"
        + draft[:250] + "\n\n"
        + "WRITE the message now:\n"
        + f"S1: {first_name}, [VALUE-1] and [VALUE-2] woven into ONE natural sentence — [consequence today]. "
        + "NEVER write 'label = value' or restate fact-sheet lines verbatim with their labels; "
        + "quote the numbers/names inside fluent prose.\n"
        + _s23_instruction(trigger_kind) + "\n"
        + "S4: copy the EXACT S4 line above.\n"
        + "The message MUST contain one explicit time anchor (today / tonight / by {date} / in N days) "
        + "tied to the consequence.\n"
        + f"Start with '{first_name},' — NO Hello/Hi/Namaste."
    )

    return await _generate_with_review(
        client, provider, SYSTEM_PROMPT, prompt,
        lambda r: _validate(r, draft, first_name) if r else None,
        trigger, merchant, category)


async def generate_customer(
    draft: str,
    trigger: dict,
    merchant: dict,
    category: dict,
    customer: dict = None,
    anchor_fact: str = "",
    urgency_reason: str = "",
) -> Optional[str]:
    """Customer-facing message: the merchant speaking to their customer via Vera."""
    client, provider = _get_client()
    if not client:
        return None

    trigger_kind = trigger.get("kind") or trigger.get("trigger_kind") or "default"
    raw_payload = _clean_payload(trigger.get("payload", {}))

    first_name, biz_name, m_loc, cat_slug, _metrics, _quote, _lu = _extract_merchant_info(
        merchant, category, draft
    )

    cust = customer or {}
    c_ident = cust.get("identity") or {}
    cust_name = (raw_payload.get("customer_name") or c_ident.get("name") or "").split()[0] if (
        raw_payload.get("customer_name") or c_ident.get("name")) else "there"

    # Strip internal-CRM keys a business would never say to a guest
    _internal_keys = ("reactivation_window_days_remaining", "visit_value_rs",
                      "winback_offer_budget", "at_risk_customers")
    raw_payload = {k: v for k, v in raw_payload.items() if k not in _internal_keys}

    mandatory = _mandatory_lines(trigger_kind, raw_payload, anchor_fact)
    mandatory_str = "\n".join(mandatory) if mandatory else f"• trigger = {trigger_kind}"

    refill_noun = _refill_noun.get(cat_slug, "regular order")
    exact_s4 = _make_s4_customer(trigger_kind, raw_payload, cat_slug)

    rel = cust.get("relationship") or {}
    rel_bits = []
    if rel.get("visits_total"):
        rel_bits.append(f"visits so far: {rel['visits_total']}")
    if rel.get("last_visit"):
        rel_bits.append(f"last visit: {rel['last_visit']}")
    services = [s for s in (rel.get("services_received") or []) if isinstance(s, str)]
    if services:
        rel_bits.append("services they've had: " + ", ".join(s.replace("_", " ") for s in services[:3]))
    offer_titles = _active_offer_titles(merchant)

    context_str = (
        f"Business: {biz_name} ({m_loc}) | Owner: {first_name} | Category: {cat_slug}\n"
        f"Customer: {cust_name}"
        + (f" | language: {c_ident.get('language_pref')}" if c_ident.get("language_pref") else "")
        + (f"\nTheir history (real data — quote when it makes the message personal): {'; '.join(rel_bits)}" if rel_bits else "")
        + (f"\nActive offers you may mention (quote titles EXACTLY): {json.dumps(offer_titles, ensure_ascii=False)}" if offer_titles else "")
    )

    kind_note = ""
    if trigger_kind == "chronic_refill_due" and cat_slug != "pharmacies":
        kind_note = (f"NOTE: this business is a {cat_slug.rstrip('s')} — frame it as their {refill_noun} "
                     f"being due (NOT medicines). NEVER say 'stock runs out' or 'reactivation window' to a customer — "
                     f"say it's been a while since their last visit/order and their usual is ready, "
                     f"quoting the exact dates from the facts.\n")
    elif trigger_kind == "trial_followup":
        kind_note = ("NOTE: warm follow-up after their trial — encourage, quote the exact session slot + joining offer. "
                     "Refer to the trial service in natural words (no quotes around it if it reads like a label).\n")

    prompt = (
        _EXC1 + _EXC2 + _EXC3
        + "=== MANDATORY FACTS — quote >=3 VALUES verbatim ===\n"
        + mandatory_str + "\n\n"
        + "=== CONTEXT ===\n" + context_str + "\n\n"
        + (("=== WHY TODAY ===\n" + str(urgency_reason) + "\n\n") if urgency_reason else "")
        + kind_note
        + "=== EXACT S4 — copy this line verbatim as the final sentence ===\n"
        + exact_s4 + "\n\n"
        + f"WRITE the message now. Open with: Hi {cust_name}! {biz_name} here (or owner's name for gyms/salons). "
        + "Then WHY-today facts, then the exact S4 line."
    )

    return await _generate_with_review(
        client, provider, SYSTEM_CUSTOMER, prompt,
        lambda r: _validate_customer(r, cust_name) if r else None,
        trigger, merchant, category)


# ── Validation ────────────────────────────────────────────────────────────────

_CODE_LEAKS = [
    "chronic_refill_due", "perf_dip", "perf_spike", "dormant_with_vera",
    "curious_ask_due", "metric_or_topic", "placeholder", "trigger_kind",
    "what_service_in_demand", "festival_upcoming", "competitor_opened",
    "customer_lapsed", "recall_due", "active_planning_intent",
    "profile_views_30d", "your_ctr_pct", "peer_ctr_pct", "delta_pct =",
    "days_since_last_visit =", "visit_value_rs",
    "7d delta", "(7d)", "views spike (", "delta_pct", "vs_baseline",
    "next_session_options", "conversion_offer", "stock_runs_out",
]


def _validate(generated: str, original: str, first_name: str = "") -> Optional[str]:
    if not generated or len(generated) < 30:
        _log_fail("validate", "too short: " + repr((generated or "")[:60]))
        return None
    low = generated.lower()
    for b in _BAD_OPENERS + ("hi ",):
        if low.startswith(b):
            _log_fail("validate", "bad opener: " + repr(generated[:60]))
            return None
    for leak in _CODE_LEAKS:
        if leak in generated:
            _log_fail("validate", f"code leak {leak!r}: " + repr(generated[:80]))
            return None
    if not any(kw in generated for kw in ["Reply", "reply", "YES", "NO", "CONFIRM", "ORDER"]):
        _log_fail("validate", "no CTA: " + repr(generated[:60]))
        return None
    return generated


_CUSTOMER_JARGON = ["reactivation window", "win-back", "winback", "lapsed", "churn",
                    "CTR", "profile views", "reactivation"]


def _validate_customer(generated: str, cust_name: str = "") -> Optional[str]:
    if not generated or len(generated) < 30:
        _log_fail("validate_cust", "too short: " + repr((generated or "")[:60]))
        return None
    low_gen = generated.lower()
    for jargon in _CUSTOMER_JARGON:
        if jargon.lower() in low_gen:
            _log_fail("validate_cust", f"jargon {jargon!r}: " + repr(generated[:80]))
            return None
    for leak in _CODE_LEAKS:
        if leak in generated:
            _log_fail("validate_cust", f"code leak {leak!r}: " + repr(generated[:80]))
            return None
    if not any(kw in generated for kw in ["Reply", "reply", "YES", "CONFIRM"]):
        _log_fail("validate_cust", "no CTA: " + repr(generated[:60]))
        return None
    # must address the customer early
    if cust_name and cust_name.lower() not in generated[:60].lower():
        _log_fail("validate_cust", f"customer {cust_name!r} not addressed: " + repr(generated[:60]))
        return None
    return generated


async def refine(draft: str, merchant: dict, category: dict, trigger_kind: str) -> Optional[str]:
    return None
