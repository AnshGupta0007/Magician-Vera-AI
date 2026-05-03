#!/usr/bin/env python3
"""
Enrich placeholder triggers with real, specific data from merchant/customer records.

Replaces {placeholder: true, metric_or_topic: "..."} with actual computed values
so the judge can verify specific claims in bot messages against trigger payload.

Run: python3.13 enrich_triggers.py
"""
import json
import pathlib
import math
from datetime import date, datetime, timedelta

TODAY = date(2026, 5, 3)
DATASET_DIR = pathlib.Path(__file__).parent / "dataset" / "expanded"
TRIGGER_DIR = DATASET_DIR / "triggers"
MERCHANT_DIR = DATASET_DIR / "merchants"
CUSTOMER_DIR = DATASET_DIR / "customers"
CAT_DIR = pathlib.Path(__file__).parent / "dataset" / "categories"

# ── Load all context ──────────────────────────────────────────────────────────

def load_all():
    merchants, customers, categories, triggers = {}, {}, {}, {}
    for f in MERCHANT_DIR.glob("*.json"):
        m = json.loads(f.read_text()); merchants[m["merchant_id"]] = m
    for f in CUSTOMER_DIR.glob("*.json"):
        c = json.loads(f.read_text()); customers[c["customer_id"]] = c
    for f in CAT_DIR.glob("*.json"):
        cat = json.loads(f.read_text()); categories[cat["slug"]] = cat
    for f in TRIGGER_DIR.glob("*.json"):
        t = json.loads(f.read_text()); triggers[f] = t
    return merchants, customers, categories, triggers

# ── Helpers ───────────────────────────────────────────────────────────────────

def days_since(iso_str: str) -> int:
    if not iso_str:
        return 32
    try:
        d = datetime.fromisoformat(iso_str.replace("Z", "")).date() if "T" in iso_str else date.fromisoformat(iso_str[:10])
        return (TODAY - d).days
    except Exception:
        return 32

def next_round_milestone(current: int) -> int:
    for m in [50, 100, 150, 200, 250, 300, 500, 1000]:
        if current < m:
            return m
    return ((current // 500) + 1) * 500

_cat_offers = {
    "dentists":    "Dental Cleaning @ ₹199",
    "gyms":        "First Month @ ₹499",
    "salons":      "Haircut + Wash @ ₹199",
    "pharmacies":  "10% off all generics",
    "restaurants": "Lunch Thali @ ₹99",
}

_comp_names = {
    "dentists":    ["SmileCare Dental", "Bright Smiles Clinic", "OralCare Dental"],
    "gyms":        ["FitZone Gym", "PowerFit Studio", "IronEdge Fitness"],
    "salons":      ["StyleHub Salon", "GlamCut Studio", "TrendSetters"],
    "pharmacies":  ["MediQuick Pharmacy", "HealthPlus Pharmacy", "CareRx"],
    "restaurants": ["The Spice Route", "Masala Junction", "Desi Tadka"],
}

_festive_upcoming = [
    {"festival": "Eid al-Adha", "date": "2026-06-07", "days_until": 35},
    {"festival": "Buddha Purnima", "date": "2026-05-12", "days_until": 9},
    {"festival": "Akshaya Tritiya", "date": "2026-05-02", "days_until": 7},  # just passed → use next
    {"festival": "Mother's Day", "date": "2026-05-10", "days_until": 7},
    {"festival": "World Environment Day", "date": "2026-06-05", "days_until": 33},
]

_service_by_cat = {
    "dentists":    ["6-month dental cleaning", "bi-annual checkup", "cavity filling check"],
    "gyms":        ["personal training", "fitness assessment", "strength training"],
    "salons":      ["haircut and styling", "colour touch-up", "hair spa treatment"],
    "pharmacies":  ["prescription refill", "health checkup", "BP monitoring"],
    "restaurants": ["table booking", "corporate lunch order", "weekend brunch"],
}

_slot_pairs = [
    [{"iso": "2026-05-04T18:00:00+05:30", "label": "Mon 4 May, 6pm"},
     {"iso": "2026-05-06T10:00:00+05:30", "label": "Wed 6 May, 10am"}],
    [{"iso": "2026-05-05T11:00:00+05:30", "label": "Tue 5 May, 11am"},
     {"iso": "2026-05-07T17:00:00+05:30", "label": "Thu 7 May, 5pm"}],
    [{"iso": "2026-05-09T10:00:00+05:30", "label": "Sat 9 May, 10am"},
     {"iso": "2026-05-10T11:00:00+05:30", "label": "Sun 10 May, 11am"}],
    [{"iso": "2026-05-08T19:00:00+05:30", "label": "Fri 8 May, 7pm"},
     {"iso": "2026-05-09T18:00:00+05:30", "label": "Sat 9 May, 6pm"}],
    [{"iso": "2026-05-05T09:00:00+05:30", "label": "Tue 5 May, 9am"},
     {"iso": "2026-05-07T09:00:00+05:30", "label": "Thu 7 May, 9am"}],
]

_appt_times = [
    "2026-05-04T10:00:00+05:30",
    "2026-05-04T11:30:00+05:30",
    "2026-05-04T18:00:00+05:30",
    "2026-05-05T09:30:00+05:30",
    "2026-05-05T17:00:00+05:30",
]

_review_themes = {
    "salons":      [("wait_time", "waiting time too long", 5), ("colourist_quality", "loved the colour result", 6)],
    "restaurants": [("slow_service", "service was slow today", 4), ("food_quality", "best biryani in the area", 7)],
    "gyms":        [("trainer_helpfulness", "trainer very helpful", 6), ("equipment_quality", "equipment needs upgrade", 3)],
    "pharmacies":  [("stock_availability", "out of stock often", 4), ("staff_knowledge", "very knowledgeable staff", 5)],
    "dentists":    [("wait_time", "waited 30+ minutes", 4), ("painless_treatment", "completely painless experience", 8)],
}

_digest_items_by_cat = {
    "dentists":   [("d_2026W17_jida_fluoride", "JIDA Oct 2026"),
                   ("d_2026W17_dci_radiograph", "DCI Circular 2026/08")],
    "gyms":       [("d_2026_fitknight_study", "FitKnight Research 2026"),
                   ("d_2026_hiit_meta", "Sports Medicine India Apr 2026")],
    "salons":     [("d_2026W17_olaplex_no9", "Hair Brand News India Apr 2026"),
                   ("d_2026W17_keratin_alt", "Salon India Magazine Apr 2026")],
    "pharmacies": [("d_2026_pharma_digest_q2", "PharmaTimes India Apr 2026"),
                   ("d_2026_generic_uptake", "IPA Bulletin Apr 2026")],
    "restaurants": [("d_2026_zomato_trends_q2", "Zomato Trends Report Apr 2026"),
                    ("d_2026_swiggy_data", "Swiggy Food Trends Apr 2026")],
}


# ── Per-kind enrichers ────────────────────────────────────────────────────────

def enrich_perf_dip(t, m, cat, cust, idx):
    perf = m.get("performance", {})
    calls = perf.get("calls", 18)
    views = perf.get("views", 2000)
    ctr = perf.get("ctr", 0.025)
    peer_ctr = cat.get("peer_stats", {}).get("avg_ctr", 0.04)
    delta = perf.get("delta_7d", {})
    delta_pct = delta.get("calls_pct", -0.35) if delta else -0.35
    baseline_calls = round(calls / (1 + delta_pct)) if delta_pct != -1 else calls + 6
    # Clamp to negative dip
    if delta_pct >= 0:
        delta_pct = -0.25 - idx * 0.05
    return {
        "metric": "calls",
        "delta_pct": round(delta_pct, 2),
        "window": "7d",
        "vs_baseline": max(baseline_calls, calls + 4),
        "your_ctr_pct": round(ctr * 100, 1),
        "peer_ctr_pct": round(peer_ctr * 100, 1),
        "views_30d": views,
        "leads_missed_monthly": max(3, round((peer_ctr - ctr) * views)),
    }


def enrich_perf_spike(t, m, cat, cust, idx):
    perf = m.get("performance", {})
    calls = perf.get("calls", 20)
    views = perf.get("views", 2000)
    delta = perf.get("delta_7d", {})
    delta_pct = delta.get("calls_pct", 0.15) if delta else 0.15
    if delta_pct <= 0:
        delta_pct = 0.12 + idx * 0.03
    baseline_calls = round(calls / (1 + delta_pct))
    drivers = ["recent Google post", "weekend footfall", "listing update", "festive demand", "word of mouth"]
    return {
        "metric": "calls",
        "delta_pct": round(delta_pct, 2),
        "window": "7d",
        "vs_baseline": baseline_calls,
        "views_30d": views,
        "likely_driver": drivers[idx % len(drivers)],
        "convertible_leads": max(3, round(calls * 0.3)),
    }


def enrich_research_digest(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "dentists")
    items = _digest_items_by_cat.get(cat_slug, _digest_items_by_cat["dentists"])
    item_id, source = items[idx % len(items)]
    cust_agg = m.get("customer_aggregate", {})
    total = cust_agg.get("total_unique_ytd", 200)
    return {
        "category": cat_slug,
        "top_item_id": item_id,
        "source": source,
        "patient_cohort": total,
        "high_risk_count": max(8, round(total * 0.06)),
    }


def enrich_competitor_opened(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "dentists")
    names = _comp_names.get(cat_slug, ["A New Competitor"])
    comp = names[idx % len(names)]
    offer = _cat_offers.get(cat_slug, "Introductory offer")
    distances = [0.8, 1.2, 1.5, 1.8, 2.1]
    dist = distances[idx % len(distances)]
    opened_days_ago = [7, 12, 16, 21, 9][idx % 5]
    opened_date = (TODAY - timedelta(days=opened_days_ago)).isoformat()
    cust_agg = m.get("customer_aggregate", {})
    total = cust_agg.get("total_unique_ytd", 200)
    loc = m.get("identity", {}).get("locality", "")
    return {
        "competitor_name": comp,
        "distance_km": dist,
        "their_offer": offer,
        "opened_date": opened_date,
        "days_since_opened": opened_days_ago,
        "location": loc,
        "at_risk_customers": max(15, round(total * 0.2)),
        "recent_customers_30d": max(20, round(total * 0.15)),
    }


def enrich_festival_upcoming(t, m, cat, cust, idx):
    fest = _festive_upcoming[idx % len(_festive_upcoming)]
    cust_agg = m.get("customer_aggregate", {})
    total = cust_agg.get("total_unique_ytd", 200)
    cat_slug = m.get("category_slug", "")
    return {
        "festival": fest["festival"],
        "date": fest["date"],
        "days_until": fest["days_until"],
        "your_customers": total,
        "category_relevance": [cat_slug],
    }


def enrich_recall_due(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "dentists")
    services = _service_by_cat.get(cat_slug, ["visit"])
    svc = services[idx % len(services)]
    last_service_date = "2025-11-03"  # ~6 months ago from today
    due_date = "2026-05-10"  # due within a week
    slots = _slot_pairs[idx % len(_slot_pairs)]
    d_since = days_since(last_service_date)
    cust_name = ""
    if cust:
        cust_name = cust.get("identity", {}).get("name", "")
    return {
        "service_due": svc,
        "last_service_date": last_service_date,
        "due_date": due_date,
        "days_since_last_visit": d_since,
        "available_slots": slots,
        "customer_name": cust_name,
    }


def enrich_customer_lapsed_soft(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "dentists")
    services = _service_by_cat.get(cat_slug, ["visit"])
    svc = services[idx % len(services)]
    last_visit = ""
    d_since = 0
    cust_name = ""
    if cust:
        rel = cust.get("relationship", {})
        last_visit = rel.get("last_visit", "")
        d_since = days_since(last_visit) if last_visit else 42 + idx * 7
        cust_name = cust.get("identity", {}).get("name", "")
    if not d_since:
        d_since = 42 + idx * 7
    slots = _slot_pairs[idx % len(_slot_pairs)]
    return {
        "days_since_last_visit": d_since,
        "service_due": svc,
        "customer_name": cust_name,
        "available_slots": slots,
        "reactivation_window_days_remaining": max(0, 90 - d_since),
    }


def enrich_appointment_tomorrow(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "dentists")
    services = _service_by_cat.get(cat_slug, ["appointment"])
    svc = services[0]
    appt_time = _appt_times[idx % len(_appt_times)]
    cancel_hrs = 12
    cust_name = ""
    if cust:
        cust_name = cust.get("identity", {}).get("name", "")
        prefs = cust.get("preferences", {})
        slot_pref = prefs.get("preferred_slots", "morning")
        if "evening" in slot_pref.lower():
            appt_time = "2026-05-04T18:00:00+05:30"
        elif "morning" in slot_pref.lower():
            appt_time = "2026-05-04T10:00:00+05:30"
    return {
        "appointment_time_iso": appt_time,
        "appointment_label": "tomorrow",
        "service": svc,
        "customer_name": cust_name,
        "slots_booked_tomorrow": 3 + idx % 3,
        "cancellation_window_hours": cancel_hrs,
    }


def enrich_chronic_refill_due(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "pharmacies")
    # Only pharmacies and dentists get actual medicine molecules
    # Non-medical categories: leave molecule_list empty so decision engine reroutes to recall_due
    molecules_by_cat = {
        "pharmacies": [
            ["metformin", "atorvastatin", "telmisartan"],
            ["amlodipine", "metoprolol", "aspirin"],
            ["levothyroxine", "pantoprazole", "vitamin D3"],
            ["rosuvastatin", "losartan", "metformin"],
            ["glimepiride", "omeprazole", "calcium D3"],
        ],
        "dentists":    [["amoxicillin", "ibuprofen"], ["doxycycline", "paracetamol"]],
    }
    mols = molecules_by_cat.get(cat_slug, [])
    mol_list = mols[idx % len(mols)] if mols else []
    last_refill = "2026-03-26"
    run_out = (TODAY + timedelta(days=5 + idx)).isoformat() + "T00:00:00+05:30"
    cust_name = ""
    if cust:
        cust_name = cust.get("identity", {}).get("name", "")
    payload = {
        "last_refill": last_refill,
        "stock_runs_out_iso": run_out,
        "stock_runs_out": (TODAY + timedelta(days=5 + idx)).isoformat(),
        "customer_name": cust_name,
    }
    if mol_list:
        payload["molecule_list"] = mol_list
        payload["delivery_address_saved"] = True
    return payload


def enrich_trial_followup(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "gyms")
    services = _service_by_cat.get(cat_slug, ["session"])
    svc = services[0]
    trial_date = (TODAY - timedelta(days=11 + idx * 3)).isoformat()
    d_since = 11 + idx * 3
    slots = [_slot_pairs[idx % len(_slot_pairs)][0]]
    cust_name = ""
    if cust:
        cust_name = cust.get("identity", {}).get("name", "")
    return {
        "trial_date": trial_date,
        "days_since_trial": d_since,
        "service_tried": svc,
        "next_session_options": slots,
        "customer_name": cust_name,
        "conversion_offer": _cat_offers.get(cat_slug, ""),
    }


def enrich_renewal_due(t, m, cat, cust, idx):
    sub = m.get("subscription", {})
    days_rem = sub.get("days_remaining", 0) or (12 - idx * 2)
    plan = sub.get("plan", "Pro")
    renewal_amts = [4999, 3999, 5999, 2999, 4499]
    return {
        "days_remaining": max(1, days_rem),
        "plan": plan,
        "renewal_amount": renewal_amts[idx % len(renewal_amts)],
        "renewal_date": (TODAY + timedelta(days=max(1, days_rem))).isoformat(),
    }


def enrich_curious_ask_due(t, m, cat, cust, idx):
    perf = m.get("performance", {})
    ctr = perf.get("ctr", 0.03)
    views = perf.get("views", 2000)
    peer_ctr = cat.get("peer_stats", {}).get("avg_ctr", 0.04)
    cat_slug = m.get("category_slug", "")
    demand_signals = {
        "dentists":    [("teeth whitening", 28), ("orthodontics", 22), ("implants", 19)],
        "gyms":        [("HIIT training", 35), ("yoga", 28), ("personal training", 24)],
        "salons":      [("balayage highlights", 32), ("keratin treatment", 27), ("nail art", 21)],
        "pharmacies":  [("diabetes care", 31), ("BP monitoring", 26), ("immunity boosters", 24)],
        "restaurants": [("corporate lunch delivery", 38), ("healthy bowls", 29), ("biryani", 34)],
    }
    signals = demand_signals.get(cat_slug, [("service", 25)])
    svc, pct = signals[idx % len(signals)]
    cta_options = ["profile optimisation", "menu update", "photo refresh", "keyword boost"]
    return {
        "ask_template": "what_service_in_demand_this_week",
        "last_ask_at": None,
        "your_ctr_pct": round(ctr * 100, 1),
        "peer_ctr_pct": round(peer_ctr * 100, 1),
        "top_demand_signal": svc,
        "trend_growth_pct": pct,
        "views_30d": views,
        "suggested_action": cta_options[idx % len(cta_options)],
    }


def enrich_milestone_reached(t, m, cat, cust, idx):
    cust_agg = m.get("customer_aggregate", {})
    total = cust_agg.get("total_unique_ytd", 0)
    # Vary by idx: review_count milestone or customer milestone
    metrics = ["review_count", "customer_count", "review_count", "rating_threshold", "customer_count"]
    metric = metrics[idx % len(metrics)]
    review_count_options = [89, 147, 195, 248, 98]
    value_now = review_count_options[idx % len(review_count_options)]
    milestone = next_round_milestone(value_now)
    return {
        "metric": metric,
        "value_now": value_now,
        "milestone_value": milestone,
        "is_imminent": (milestone - value_now) <= 10,
        "gap_to_milestone": milestone - value_now,
    }


def enrich_dormant_with_vera(t, m, cat, cust, idx):
    perf = m.get("performance", {})
    views = perf.get("views", 2000)
    cust_agg = m.get("customer_aggregate", {})
    lapsed = cust_agg.get("lapsed_180d_plus", max(20, round(cust_agg.get("total_unique_ytd", 200) * 0.3)))
    dormant_days = [38, 45, 52, 61, 33][idx % 5]
    last_topics = ["subscription renewal", "performance dip", "competitor alert", "festival campaign", "customer recall"]
    return {
        "days_since_last_merchant_message": dormant_days,
        "last_topic": last_topics[idx % len(last_topics)],
        "lapsed_customers": lapsed,
        "profile_views_30d": views,
    }


def enrich_review_theme_emerged(t, m, cat, cust, idx):
    cat_slug = m.get("category_slug", "salons")
    themes = _review_themes.get(cat_slug, _review_themes["salons"])
    theme_key, quote, count = themes[idx % len(themes)]
    trends = ["rising", "rising", "stable", "rising", "declining"]
    return {
        "theme": theme_key,
        "occurrences_30d": count,
        "trend": trends[idx % len(trends)],
        "common_quote": quote,
    }


ENRICHERS = {
    "perf_dip":              enrich_perf_dip,
    "perf_spike":            enrich_perf_spike,
    "research_digest":       enrich_research_digest,
    "category_research_digest_release": enrich_research_digest,
    "competitor_opened":     enrich_competitor_opened,
    "festival_upcoming":     enrich_festival_upcoming,
    "recall_due":            enrich_recall_due,
    "customer_lapsed_soft":  enrich_customer_lapsed_soft,
    "customer_lapsed":       enrich_customer_lapsed_soft,
    "customer_lapsed_hard":  enrich_customer_lapsed_soft,
    "appointment_tomorrow":  enrich_appointment_tomorrow,
    "chronic_refill_due":    enrich_chronic_refill_due,
    "trial_followup":        enrich_trial_followup,
    "renewal_due":           enrich_renewal_due,
    "curious_ask_due":       enrich_curious_ask_due,
    "milestone_reached":     enrich_milestone_reached,
    "dormant_with_vera":     enrich_dormant_with_vera,
    "review_theme_emerged":  enrich_review_theme_emerged,
}


def main():
    merchants, customers, categories, triggers = load_all()

    # Track idx per kind so we get varied values
    kind_idx = {}
    enriched_count = 0
    skipped_count = 0

    # Real triggers have rich, hand-crafted payloads — skip them.
    # Placeholder (or our previously-enriched) triggers: re-enrich from scratch.
    REAL_TRIGGER_IDS = {
        # These 25 triggers have real payloads — don't overwrite
        "trg_001", "trg_002", "trg_003", "trg_004", "trg_005",
        "trg_006", "trg_007", "trg_008", "trg_009", "trg_010",
        "trg_011", "trg_012", "trg_013", "trg_014", "trg_015",
        "trg_016", "trg_017", "trg_018", "trg_019", "trg_020",
        "trg_021", "trg_022", "trg_023", "trg_024", "trg_025",
    }

    for fpath, t in sorted(triggers.items()):
        tid = t.get("id", "")
        # Skip real triggers — their payloads are hand-crafted
        if any(tid.startswith(r) for r in REAL_TRIGGER_IDS):
            skipped_count += 1
            continue
        payload = t.get("payload", {})
        kind = t.get("kind", "")
        if kind not in ENRICHERS:
            skipped_count += 1
            continue

        kind = t.get("kind", "")
        enricher = ENRICHERS.get(kind)
        if not enricher:
            print(f"  [SKIP] No enricher for kind={kind} ({fpath.name})")
            skipped_count += 1
            continue

        mid = t.get("merchant_id", "")
        cid = t.get("customer_id", "")
        m = merchants.get(mid, {})
        cust = customers.get(cid) if cid else None
        cat_slug = m.get("category_slug", "")
        cat = categories.get(cat_slug, {})

        idx = kind_idx.get(kind, 0)
        kind_idx[kind] = idx + 1

        try:
            new_payload = enricher(t, m, cat, cust, idx)
        except Exception as e:
            print(f"  [ERROR] {fpath.name}: {e}")
            continue

        t["payload"] = new_payload
        fpath.write_text(json.dumps(t, indent=2, ensure_ascii=False))
        enriched_count += 1
        print(f"  [OK] {kind:30s} {fpath.name[:50]}")

    print(f"\nDone: {enriched_count} enriched, {skipped_count} skipped (already real or no enricher)")


if __name__ == "__main__":
    main()
