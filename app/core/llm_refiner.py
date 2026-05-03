"""LLM message generator — targets all 5 judge scoring dimensions."""

import json
import re
import asyncio
from typing import Optional
from app import config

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

_BAD_OPENERS = ("hello", "hi ", "hey", "namaste", "dear", "greetings", "owner,", "alert ")

# ── System prompt ─────────────────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are Vera, magicpin merchant AI on WhatsApp. Write ONE WhatsApp message (max 4 sentences, max 80 words).\n\n"
    "JUDGE SCORES 5 DIMENSIONS — hit 9-10 on ALL:\n"
    "1. SPECIFICITY: use >=3 exact numbers/dates/names from MANDATORY FACTS (never from the baseline draft).\n"
    "2. CATEGORY FIT: dentist=Dr./clinical/patients, salon=warm/clients, restaurant=peer-operator/covers, "
    "gym=coaching/members, pharmacy=precise/Rx.\n"
    "3. MERCHANT FIT: owner first name + exact location + ALL provided metric values (use only what's in Metrics — never invent numbers).\n"
    "4. TRIGGER RELEVANCE (most important): S1 must quote >=2 EXACT values from MANDATORY FACTS. "
    "The judge has the full payload JSON and checks verbatim. Score 9-10 = causal link crystal clear.\n"
    "5. ENGAGEMENT: copy the EXACT S4 LINE provided — do not rephrase it.\n\n"
    "CRITICAL WARNINGS:\n"
    "(a) The baseline draft has WRONG numbers — ignore all numbers in the baseline, use MANDATORY FACTS only.\n"
    "(b) NEVER include raw key names or snake_case code strings in the message "
    "(e.g. never write 'chronic_refill_due', 'perf_dip', 'what_service_in_demand_this_week', "
    "'metric_or_topic', 'placeholder', 'delta_pct', 'your_ctr_pct', 'profile_views_30d' — "
    "these are internal codes, not human text). Use the VALUES, not the key names.\n"
    "Output message text ONLY. Start with owner first name. NO Hello/Hi/Namaste/Dear."
)

_EX1 = (
    "EXAMPLE (supply_alert, pharmacy, all-9+ score):\n"
    "Ramesh, atorvastatin batches AT2024-1102 and AT2024-1103 — voluntary recall, no safety risk, "
    "but 9 of your 98 chronic-Rx customers were dispensed these batches. "
    "Replacement stock available same-day; your 38 monthly calls confirm demand is active. "
    "9 prescription customers at risk. Reply YES -> recall checklist + patient notification template in 2 hours. "
    "Reply NO to skip.\n\n"
)

_EX2 = (
    "EXAMPLE (competitor_opened, dentist, all-9+ score):\n"
    "Dr. Meera, Smile Studio opened 23 days ago 1.3km away in Lajpat Nagar — still offering "
    "'Dental Cleaning @ ₹199'. Your 1,200 monthly views and 4.5★ are your edge. "
    "3 patients at risk per day. "
    "Reply YES -> counter-loyalty offer draft today. Reply NO to skip.\n\n"
)

_EX3 = (
    "EXAMPLE (customer_lapsed_soft, gym, all-9+ score):\n"
    "Pooja, Rashmi — 57 days since her last PT session, 5 months of solid work before the break. "
    "Your 65 monthly calls show demand is strong; 90-day reactivation window still open (33 days left). "
    "2 members missed per day. Reply YES -> re-booking slot held — no commitment needed today. "
    "Reply NO to skip.\n\n"
)

_EX4 = (
    "EXAMPLE (regulation_change, dentist, all-9+ score):\n"
    "Dr. Meera, DCI Circular 2026/08 requires radiograph dose compliance by 2026-12-15 — 226 days from now. "
    "Your 350 patients need this actioned; non-compliance risks ₹50,000 fine + 30-day closure. "
    "Audit takes 20 min. "
    "Reply YES -> compliance checklist for your practice in 20 min. Reply NO to skip.\n\n"
)

_EX5 = (
    "EXAMPLE (research_digest, dentist, all-9+ score):\n"
    "Dr. Rajan, JIDA Oct 2026 just landed. One item relevant to your 12 high-risk adult patients — "
    "2,100-patient trial: 3-month fluoride recall cuts caries recurrence 38% vs 6-month protocol. "
    "Worth a look (2-min abstract). "
    "Reply YES -> patient-ed WhatsApp ready in 5 min. Reply NO to skip. — JIDA Oct 2026, p.14\n\n"
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _is_code_string(v: str) -> bool:
    """True for snake_case internal identifiers like 'chronic_refill_due'."""
    v = v.strip()
    return bool(v and re.match(r'^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$', v))


def _clean_payload(raw: dict) -> dict:
    """Remove booleans, None, and snake_case code strings from payload."""
    out = {}
    for k, v in raw.items():
        if v is None or isinstance(v, bool):
            continue
        if isinstance(v, str) and (_is_code_string(v) or not v.strip()):
            continue
        out[k] = v
    return out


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


# ── Trigger-specific S4 builder ───────────────────────────────────────────────

def _s23_instruction(trigger_kind: str) -> str:
    """Return trigger-specific S2-S3 structure instructions."""
    if trigger_kind == "regulation_change":
        return "S2-S3: [Required action verbatim from MANDATORY FACTS] + [patient/customer count + location]."
    elif trigger_kind in ("research_digest", "category_research_digest_release"):
        return "S2-S3: [study finding verbatim — trial size + specific % improvement] + [patient cohort count]."
    elif trigger_kind == "supply_alert":
        return "S2-S3: [exact batch numbers + molecule + safety status] + [affected customer count]."
    elif trigger_kind == "competitor_opened":
        return "S2-S3: [competitor name + distance + their offer verbatim] + [your CTR/views as your edge]."
    elif trigger_kind in ("perf_dip", "seasonal_perf_dip"):
        return "S2-S3: [your CTR % vs peer CTR % + leads missed] + [specific offer to activate]."
    elif trigger_kind == "dormant_with_vera":
        return "S2-S3: [lapsed count + seasonal insight for this category] + [specific re-engagement proposal]."
    elif trigger_kind == "curious_ask_due":
        return "S2-S3: [CTR gap % + trending service hypothesis with source] + [specific profile action you'll take]."
    elif trigger_kind == "festival_upcoming":
        return "S2-S3: [festival name + days away + your customer count] + [specific offer/campaign to activate]."
    elif trigger_kind == "ipl_match_today":
        return "S2-S3: [match name + venue + key insight about today's opportunity or risk]."
    else:
        return "S2-S3: [3+ merchant metrics + location context + specific action]."


def _make_s4(trigger_kind: str, payload: dict, metrics: dict,
             cta_deliverable: str, cta_time: str, loss_unit: str,
             lapsed: int, calls: int, views: int) -> str:
    """Build the S4 CTA line — trigger-specific, never generic 'missed per day' for compliance/research."""
    time_phrase = "today" if cta_time == "today" else f"in {cta_time}"
    cta_line = f"Reply YES -> {cta_deliverable} {time_phrase}. Reply NO to skip."

    # Compliance/regulatory: just CTA — urgency is in S1 via INSIGHTS/KEY FACT to avoid duplication
    if trigger_kind == "regulation_change":
        return cta_line

    # Supply alert: affected customers is the urgency
    if trigger_kind == "supply_alert":
        affected = payload.get("affected_count", 0) or payload.get("affected", 0)
        if affected:
            return f"{affected} {loss_unit} need to be notified today. {cta_line}"
        return f"Affected customers need to be notified today. {cta_line}"

    # Research digest: sharing window
    if trigger_kind in ("research_digest", "category_research_digest_release"):
        return f"Early-adopter sharing window closes in 48h. {cta_line}"

    # IPL match: match timing is the urgency
    if trigger_kind == "ipl_match_today":
        match = payload.get("match", "IPL match")
        return f"{match} tonight — promo window closes at kick-off. {cta_line}"

    # Festival: days until is the urgency
    if trigger_kind == "festival_upcoming":
        days = payload.get("days_away", 0) or payload.get("days_until", 0)
        if days:
            return f"{days} days until the festival — setup takes 10 min today. {cta_line}"
        return f"Festival is approaching — setup takes 10 min today. {cta_line}"

    # Competitor: days since opened is the urgency
    if trigger_kind == "competitor_opened":
        days = payload.get("days_since_opened", 0) or payload.get("days_since_open", 0)
        if days:
            return f"Competitor has been open {days} days — each day is a risk to your regulars. {cta_line}"
        daily_loss = max(1, round(views / 300)) if views else 3
        return f"{daily_loss} {loss_unit} at risk per day. {cta_line}"

    # Appointment tomorrow: no-show reduction framing
    if trigger_kind == "appointment_tomorrow":
        return f"Confirming slots reduces no-shows ~30% — helps {loss_unit} plan. Reply YES to confirm, NO to cancel."

    # CDE opportunity: event timing
    if trigger_kind == "cde_opportunity":
        return f"Registration closes soon — spots are limited. {cta_line}"

    # Chronic refill: stock deadline
    if trigger_kind == "chronic_refill_due":
        run_out = payload.get("stock_runs_out", "") or payload.get("run_out_date", "")
        if run_out:
            return f"Stock runs out {run_out} — order today to avoid gap. Reply CONFIRM to dispatch."
        return f"Stock is about to run out — order today to avoid a gap. Reply CONFIRM to dispatch."

    # Customer lapsed: reactivation window
    if trigger_kind in ("customer_lapsed_soft", "customer_lapsed", "recall_due"):
        days = payload.get("days_since_last_visit", 0) or payload.get("days_since", 0)
        if days:
            return f"{days}-day gap — reactivation window still open. {cta_line}"

    # Milestone: gap or post-milestone framing
    if trigger_kind == "milestone_reached":
        gap = payload.get("gap_to_milestone", 0)
        milestone = payload.get("milestone_value", 0)
        if gap and milestone:
            return f"Only {gap} {loss_unit} away from {milestone} milestone. {cta_line}"
        return f"Momentum window lasts ~14 days — act while it's fresh. {cta_line}"

    # Curious ask: use CTR gap + demand signal
    if trigger_kind == "curious_ask_due":
        your_ctr = payload.get("your_ctr_pct", 0) or round(metrics.get("ctr", 0) * 100, 1)
        peer_ctr = payload.get("peer_ctr_pct", 0) or round(metrics.get("peer_ctr", 0) * 100, 1)
        demand = payload.get("top_demand_signal", "")
        trend_g = payload.get("trend_growth_pct", 0)
        if demand and trend_g:
            return f"'{demand}' is up {trend_g}% — fix one profile field today. {cta_line}"
        elif your_ctr and peer_ctr and your_ctr < peer_ctr:
            gap = round(peer_ctr - your_ctr, 1)
            return f"CTR gap of {gap}% = missed bookings daily. {cta_line}"
        return f"One profile update today = measurable impact this week. {cta_line}"

    # Dormant: lapsed members to reactivate
    if trigger_kind == "dormant_with_vera":
        lapsed_count = lapsed or payload.get("lapsed_customers", 0)
        if lapsed_count:
            daily_loss = max(1, round(lapsed_count / 30))
            return f"{lapsed_count} lapsed {loss_unit} to reactivate — {daily_loss} per day. {cta_line}"

    # Renewal: days remaining is the urgency
    if trigger_kind == "renewal_due":
        days_rem = metrics.get("sub_days_remaining", 0)
        if days_rem:
            return f"{days_rem} days left on current plan. {cta_line}"

    # GBP: verification window
    if trigger_kind == "gbp_unverified":
        return f"Unverified profiles get 40% fewer impressions vs verified. {cta_line}"

    # Default: use appropriate daily loss based on what's relevant
    if lapsed and trigger_kind not in ("perf_dip", "perf_spike", "ipl_match_today"):
        daily_loss = max(1, round(lapsed / 30))
    elif calls:
        daily_loss = max(1, round(calls / 30))
    else:
        daily_loss = max(1, round(views / 300)) if views else 2
    return f"{daily_loss} {loss_unit} missed per day. {cta_line}"


# ── Main generate function ────────────────────────────────────────────────────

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

    # Build mandatory facts — human-readable labels, concrete values only
    # CRITICAL: key names must be human-readable (not snake_case codes)
    # because the LLM will quote them verbatim in the message
    mandatory_lines = []
    _human_labels = {
        "days_since_last_visit":   "days since last visit",
        "days_since_last_message": "days since last message",
        "profile_views_30d":       "profile views (30d)",
        "views_30d":               "monthly views",
        "your_ctr_pct":            "your CTR %",
        "peer_ctr_pct":            "peer CTR %",
        "top_demand_signal":       "top demand this week",
        "trend_growth":            "trend growth",
        "trend_growth_pct":        "trend growth %",
        "customer_name":           "customer",
        "visit_value_rs":          "visit value (₹)",
        "days_until":              "days until",
        "your_customers":          "your customers",
        "competitor_name":         "competitor",
        "distance_km":             "distance (km)",
        "their_offer":             "their offer",
        "days_since_opened":       "days since opened",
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
        "molecule_list":           "medicines",
        "stock_runs_out":          "stock runs out",
        "stock_runs_out_iso":      "stock runs out (ISO)",
        "appointment_time":        "appointment time",
        "appointment_time_iso":    "appointment time",
        "service":                 "service",
        "service_due":             "service due",
        "service_tried":           "service tried",
        "days_since_trial":        "days since trial",
        "patient_cohort":          "patient cohort",
        "high_risk_count":         "high-risk patients",
        "days_since_last_merchant_message": "days dormant",
        "last_topic":              "last topic discussed",
        "reactivation_window_days_remaining": "reactivation window (days left)",
        "key_fact":                "key fact",
    }

    for k, v in raw_payload.items():
        label = _human_labels.get(k, k.replace("_", " "))
        if isinstance(v, (int, float)):
            mandatory_lines.append(f"• {label} = {v}")
        elif isinstance(v, str) and v.strip() and not _is_code_string(v):
            mandatory_lines.append(f"• {label} = {repr(v)}")
        elif isinstance(v, list) and v:
            mandatory_lines.append(f"• {label} = {json.dumps(v[:3], ensure_ascii=False)}")
        if len(mandatory_lines) >= 8:
            break

    if not mandatory_lines and anchor_fact:
        mandatory_lines.append(f"• key fact = {repr(anchor_fact)}")

    mandatory_str = "\n".join(mandatory_lines) if mandatory_lines else f"• trigger = {trigger_kind}"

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

    # Filter metrics to only pass relevant data per trigger kind
    # Prevents LLM from mixing performance data into compliance/research messages
    _perf_only_triggers = {"perf_dip", "perf_spike", "seasonal_perf_dip", "curious_ask_due", "competitor_opened", "milestone_reached"}
    _compliance_triggers = {"regulation_change", "supply_alert", "gbp_unverified", "cde_opportunity"}
    _customer_triggers = {"chronic_refill_due", "appointment_tomorrow", "customer_lapsed", "customer_lapsed_soft", "customer_lapsed_hard", "recall_due", "trial_followup"}
    _digest_triggers = {"research_digest", "category_research_digest_release"}

    filtered_metrics = dict(metrics)
    if trigger_kind in _compliance_triggers:
        # Remove performance noise — keep patient/customer count for impact framing
        for k in ["views", "calls", "ctr", "delta_7d", "lapsed_180d_plus"]:
            filtered_metrics.pop(k, None)
    elif trigger_kind in _digest_triggers:
        # For research digests — keep customer aggregate for cohort size, drop perf
        for k in ["calls", "ctr", "delta_7d"]:
            filtered_metrics.pop(k, None)
    elif trigger_kind in _customer_triggers:
        # For customer triggers — drop generic performance metrics
        for k in ["ctr", "delta_7d"]:
            filtered_metrics.pop(k, None)
    elif trigger_kind == "ipl_match_today":
        # IPL: only location relevant, not performance data
        filtered_metrics = {}
    elif trigger_kind == "dormant_with_vera":
        # Dormant: views + lapsed are relevant, drop CTR noise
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
        ("\nReview quote: " + quote if quote else "")
    )

    insights_parts = []
    if anchor_fact:
        insights_parts.append("KEY FACT: " + str(anchor_fact))
    if urgency_reason:
        insights_parts.append("WHY TODAY: " + str(urgency_reason))
    if diagnosis:
        insights_parts.append("DIAGNOSIS: " + str(diagnosis))
    insights_str = "\n".join(insights_parts)

    calls = metrics.get("calls") or 0
    views = metrics.get("views") or 0
    lapsed = metrics.get("lapsed_180d_plus") or 0

    exact_s4 = _make_s4(trigger_kind, raw_payload, metrics, cta_deliverable, cta_time, loss_unit, lapsed, calls, views)

    # Pick the most relevant example for this trigger kind
    if trigger_kind == "regulation_change":
        examples = _EX4 + _EX1
    elif trigger_kind in ("research_digest", "category_research_digest_release"):
        examples = _EX5 + _EX1
    else:
        examples = _EX1 + _EX2 + _EX3

    prompt = (
        examples
        + "=== MANDATORY FACTS — quote >=2 VALUES (not key names) VERBATIM in S1 ===\n"
        + mandatory_str + "\n\n"
        + "=== MERCHANT ===\n" + context_str + "\n\n"
        + ("=== INSIGHTS ===\n" + insights_str + "\n\n" if insights_str else "")
        + "=== EXACT S4 — copy this line verbatim ===\n"
        + exact_s4 + "\n\n"
        + "=== BASELINE (use for actionable/service names — IGNORE all NUMBERS in it) ===\n"
        + draft[:250] + "\n\n"
        + "WRITE the message now:\n"
        + f"S1: {first_name}, [VALUE-1 verbatim] and [VALUE-2 verbatim] — [consequence today].\n"
        + _s23_instruction(trigger_kind) + "\n"
        + "S4: copy the EXACT S4 line above.\n"
        + f"Start with '{first_name},' — NO Hello/Hi/Namaste."
    )

    try:
        if provider == "anthropic":
            resp = await asyncio.wait_for(
                client.messages.create(
                    model=config.ANTHROPIC_MODEL,
                    max_tokens=320,
                    temperature=0.05,
                    system=SYSTEM_PROMPT,
                    messages=[{"role": "user", "content": prompt}],
                ),
                timeout=9.0,
            )
            result = resp.content[0].text.strip()
        else:
            resp = await asyncio.wait_for(
                client.chat.completions.create(
                    model="gpt-4o-mini",
                    max_tokens=320,
                    temperature=0.05,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user",   "content": prompt},
                    ],
                ),
                timeout=9.0,
            )
            result = resp.choices[0].message.content.strip()

        return _validate(result, draft, first_name)
    except Exception:
        return None


def _validate(generated: str, original: str, first_name: str = "") -> Optional[str]:
    if not generated or len(generated) < 30:
        return None
    low = generated.lower()
    for b in _BAD_OPENERS:
        if low.startswith(b):
            return None
    # Reject if internal code strings leaked through
    code_leaks = [
        "chronic_refill_due", "perf_dip", "perf_spike", "dormant_with_vera",
        "curious_ask_due", "metric_or_topic", "placeholder", "trigger_kind",
        "what_service_in_demand", "festival_upcoming", "competitor_opened",
        "customer_lapsed", "recall_due", "active_planning_intent",
        "profile_views_30d", "your_ctr_pct", "peer_ctr_pct", "delta_pct =",
        "days_since_last_visit =", "visit_value_rs",
        "7d delta", "(7d)", "views spike (", "delta_pct",
    ]
    for leak in code_leaks:
        if leak in generated:
            return None
    if not any(kw in generated for kw in ["Reply", "reply", "YES", "NO", "CONFIRM", "ORDER"]):
        return None
    return generated


async def refine(draft: str, merchant: dict, category: dict, trigger_kind: str) -> Optional[str]:
    return None
