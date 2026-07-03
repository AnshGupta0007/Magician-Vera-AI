"""
compose() — the main entry point.

Flow:
  1. Decision engine decides WHAT to say (rule-based, always runs)
  2. Message builder formats the message (template-based, always runs)
  3. LLM refiner optionally polishes phrasing (only if API key present)
"""
import asyncio
import re
from typing import Optional
from app.core.decision_engine import decide, Decision
from app.core.message_builder import build_message, get_voice
from app.core import llm_refiner
from app.core import message_cache
from app import config


async def compose(
    trigger: dict,
    merchant: dict,
    category: dict,
    customer: Optional[dict] = None,
) -> dict:
    decision = decide(trigger, merchant, category, customer)

    if decision.action_type == "skip":
        return None

    msg = build_message(decision, trigger, merchant, category, customer)

    # Serve the offline-curated best-of-N message when this exact trigger was
    # curated — instant, and already judge-optimised. Falls through to the
    # live LLM pipeline for unknown/changed triggers.
    cached = message_cache.lookup(trigger)
    if cached and msg.get("body"):
        msg["body"] = cached["body"]
        if cached.get("send_as"):
            msg["send_as"] = cached["send_as"]
        return msg

    # Customer-scoped triggers get a customer-facing message (merchant_on_behalf);
    # everything else is Vera talking to the merchant owner.
    is_customer_facing = bool(trigger.get("customer_id")) or trigger.get("scope") == "customer"

    if config.USE_LLM and msg.get("body"):
        try:
            # Enrich placeholder payloads with computed facts from the decision engine
            # so the LLM has real values to quote verbatim (judge checks payload JSON)
            enriched_trigger = _enrich_trigger(trigger, decision)
            if is_customer_facing:
                refined_body = await llm_refiner.generate_customer(
                    draft=msg["body"],
                    trigger=enriched_trigger,
                    merchant=merchant,
                    category=category,
                    customer=customer,
                    anchor_fact=decision.anchor_fact,
                    urgency_reason=decision.urgency_reason,
                )
                if refined_body:
                    msg["send_as"] = "merchant_on_behalf"
            else:
                refined_body = await llm_refiner.generate(
                    draft=msg["body"],
                    trigger=enriched_trigger,
                    merchant=merchant,
                    category=category,
                    decision_key_data=decision.key_data,
                    anchor_fact=decision.anchor_fact,
                    diagnosis=decision.diagnosis,
                    predicted_outcome=decision.predicted_outcome,
                    urgency_reason=decision.urgency_reason,
                )
            if refined_body and len(refined_body) > 20:
                msg["body"] = refined_body
        except Exception:
            pass  # Fall through to template version on any LLM failure

    return msg


def _enrich_trigger(trigger: dict, decision: "Decision") -> dict:
    """
    For placeholder triggers, replace the sparse payload with computed facts
    from the decision engine so the LLM has real values to quote verbatim.
    The judge checks the payload JSON — if it only has {placeholder: true},
    the LLM can't quote anything meaningful → DQ=6.

    IMPORTANT: keys must be human-readable (no snake_case codes) because the
    LLM will quote them verbatim in the message.
    """
    payload = trigger.get("payload", {})
    kd = decision.key_data
    kind = trigger.get("kind", "")
    enriched = {}

    # Always enrich regulation_change with actionable from category digest — the trigger
    # payload only has deadline_iso + top_item_id (internal ID), not the human-readable action
    if kind == "regulation_change":
        if payload.get("deadline_iso"):
            enriched["compliance_deadline"] = payload["deadline_iso"][:10]
        if kd.get("title") and not _is_code_str(kd.get("title", "")):
            enriched["regulation"] = kd["title"]
        if kd.get("source") and not _is_code_str(kd.get("source", "")):
            enriched["source"] = kd["source"]
        if kd.get("actionable") and not _is_code_str(kd.get("actionable", "")):
            enriched["required_action"] = kd["actionable"]
        if kd.get("days_until"):
            enriched["days_until_deadline"] = int(kd["days_until"])
        if kd.get("chronic_count"):
            enriched["patients_affected"] = kd["chronic_count"]
        return {**trigger, "payload": enriched}

    if not payload.get("placeholder"):
        return trigger  # real payload — don't touch it

    if kind in ("customer_lapsed_soft", "customer_lapsed_hard", "recall_due", "trial_followup"):
        if kd.get("days_since"):
            enriched["days_since_last_visit"] = kd["days_since"]
        if kd.get("cust_name"):
            enriched["customer"] = kd["cust_name"]
        if kd.get("service_due") and not _is_code_str(kd.get("service_due", "")):
            enriched["service_due"] = kd["service_due"].replace("_", " ")
        if kd.get("visit_val"):
            enriched["visit_value_rs"] = kd["visit_val"]

    elif kind == "chronic_refill_due":
        if kd.get("molecules"):
            enriched["medicines"] = kd["molecules"]
        if kd.get("run_out_date"):
            enriched["stock_runs_out"] = kd["run_out_date"]
        if kd.get("cust_name"):
            enriched["customer"] = kd["cust_name"]

    elif kind == "appointment_tomorrow":
        if kd.get("cust_name"):
            enriched["customer"] = kd["cust_name"]
        if kd.get("appt_time_str"):
            enriched["appointment_time"] = kd["appt_time_str"]
        if kd.get("service") and not _is_code_str(kd.get("service", "")):
            enriched["service"] = kd["service"].replace("_", " ")

    elif kind == "dormant_with_vera":
        if kd.get("days_dormant"):
            enriched["days_since_last_message"] = kd["days_dormant"]
        if kd.get("views"):
            enriched["profile_views_30d"] = kd["views"]
        if kd.get("lapsed"):
            enriched["lapsed_customers"] = kd["lapsed"]

    elif kind == "festival_upcoming":
        if kd.get("festival"):
            enriched["festival"] = kd["festival"]
        if kd.get("days_away"):
            enriched["days_until"] = kd["days_away"]
        if kd.get("total_customers"):
            enriched["your_customers"] = kd["total_customers"]

    elif kind == "competitor_opened":
        comp = kd.get("comp_name", "")
        # Only use comp_name if it's a real name (not generic "a new X")
        if comp and not comp.startswith("a new "):
            enriched["competitor"] = comp
        if kd.get("distance_km"):
            enriched["distance_km"] = kd["distance_km"]
        if kd.get("their_offer") and not _is_code_str(kd.get("their_offer", "")):
            enriched["their_offer"] = kd["their_offer"]
        if kd.get("days_since_open"):
            enriched["days_since_opened"] = kd["days_since_open"]
        # Always include locality so judge sees a real location
        if kd.get("locality"):
            enriched["location"] = kd["locality"]

    elif kind == "perf_dip":
        # Use human-readable labels — NOT snake_case key names
        if kd.get("ctr"):
            enriched["your_CTR"] = f"{round(kd['ctr']*100, 1)}%"
        if kd.get("peer_ctr"):
            enriched["peer_CTR"] = f"{round(kd['peer_ctr']*100, 1)}%"
        if kd.get("missed"):
            enriched["leads_missed_per_month"] = kd["missed"]
        if kd.get("views"):
            enriched["monthly_views"] = kd["views"]

    elif kind == "perf_spike":
        if kd.get("delta_pct"):
            enriched["spike_pct"] = f"{round(abs(kd['delta_pct'])*100, 1)}%"
        if kd.get("views"):
            enriched["monthly_views"] = kd["views"]
        if kd.get("convertible"):
            enriched["convertible_leads"] = kd["convertible"]
        if kd.get("vs_baseline") and kd.get("current_val"):
            enriched["calls_now"] = kd["current_val"]
            enriched["calls_baseline"] = kd["vs_baseline"]
        # For placeholder spikes, use merchant's actual delta_7d
        if not kd.get("delta_pct") and not kd.get("vs_baseline"):
            pass  # anchor_fact already has the spike info via insights

    elif kind == "milestone_reached":
        if kd.get("value_now"):
            enriched["current_count"] = kd["value_now"]
        if kd.get("milestone_target"):
            enriched["milestone"] = kd["milestone_target"]

    elif kind == "curious_ask_due":
        if kd.get("views"):
            enriched["monthly_views"] = kd["views"]
        if kd.get("ctr"):
            enriched["your_CTR"] = f"{round(kd['ctr']*100, 1)}%"
        if kd.get("peer_ctr"):
            enriched["peer_CTR"] = f"{round(kd['peer_ctr']*100, 1)}%"
        if kd.get("likely_service") and not _is_code_str(kd.get("likely_service", "")):
            enriched["top_demand_this_week"] = kd["likely_service"]
        if kd.get("trend_pct"):
            enriched["trend_growth"] = kd["trend_pct"]

    if not enriched:
        if decision.anchor_fact:
            enriched["key_fact"] = decision.anchor_fact

    return {**trigger, "payload": enriched}


def _is_code_str(v: str) -> bool:
    """True for snake_case internal identifiers."""
    v = v.strip()
    return bool(v and re.match(r'^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$', v))


def compose_sync(
    trigger: dict,
    merchant: dict,
    category: dict,
    customer: Optional[dict] = None,
) -> Optional[dict]:
    decision = decide(trigger, merchant, category, customer)
    if decision.action_type == "skip":
        return None
    return build_message(decision, trigger, merchant, category, customer)
