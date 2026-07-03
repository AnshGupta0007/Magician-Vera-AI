#!/usr/bin/env python3
"""Offline best-of-N message curator.

For every trigger in the expanded dataset:
  1. Run the normal decision engine + template builder.
  2. Generate candidates with the LLM refiner at two temperatures
     (VERA_RELAXED=1 removes tick-deadline budget gates).
  3. Score every candidate twice with the judge model (gpt-4o-mini,
     same rubric as the evaluation) and keep the highest average.
  4. Write winners to app/data/curated_messages.json, which the composer
     serves instantly at tick time (payload-hash validated).

Run:  VERA_RELAXED=1 python3.13 curate_messages.py [--limit N] [--only trg_id,...]
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("VERA_RELAXED", "1")

sys.path.insert(0, str(Path(__file__).parent))

from app.core.decision_engine import decide
from app.core.message_builder import build_message
from app.core.composer import _enrich_trigger
from app.core import llm_refiner, message_cache

ROOT = Path(__file__).parent
DATASET = ROOT / "dataset"
OUT = ROOT / "app" / "data" / "curated_messages.json"

TEMPS = [0.05, 0.7]
SCORE_RUNS = 2          # judge-model scorings per candidate
CONCURRENCY = 4


def load_dataset():
    cats, merchants, customers, triggers = {}, {}, {}, {}
    for f in (DATASET / "categories").glob("*.json"):
        d = json.load(open(f))
        cats[d.get("slug", f.stem)] = d
    for f in (DATASET / "expanded" / "merchants").glob("*.json"):
        d = json.load(open(f))
        merchants[d["merchant_id"]] = d
    for f in (DATASET / "expanded" / "customers").glob("*.json"):
        d = json.load(open(f))
        customers[d["customer_id"]] = d
    for f in sorted((DATASET / "expanded" / "triggers").glob("*.json")):
        d = json.load(open(f))
        triggers[d["id"]] = d
    return cats, merchants, customers, triggers


async def gen_candidate(trigger, merchant, category, customer, decision, draft,
                        is_customer_facing):
    enriched = _enrich_trigger(trigger, decision)
    if is_customer_facing:
        body = await llm_refiner.generate_customer(
            draft=draft, trigger=enriched, merchant=merchant, category=category,
            customer=customer, anchor_fact=decision.anchor_fact,
            urgency_reason=decision.urgency_reason)
        return body, "merchant_on_behalf"
    body = await llm_refiner.generate(
        draft=draft, trigger=enriched, merchant=merchant, category=category,
        decision_key_data=decision.key_data, anchor_fact=decision.anchor_fact,
        diagnosis=decision.diagnosis, predicted_outcome=decision.predicted_outcome,
        urgency_reason=decision.urgency_reason)
    return body, None


async def score_candidate(body, trigger, merchant, category):
    client, provider = llm_refiner._get_client()
    totals = []
    detail = None
    for _ in range(SCORE_RUNS):
        s = await llm_refiner._self_score(client, provider, body, trigger, merchant, category)
        if s:
            totals.append(s["total"])
            detail = s
    if not totals:
        return 0, None
    return sum(totals) / len(totals), detail


async def curate_one(tid, trigger, merchant, category, customer, results, sem, prev=None):
    async with sem:
        decision = decide(trigger, merchant, category, customer)
        if decision.action_type == "skip":
            return
        msg = build_message(decision, trigger, merchant, category, customer)
        draft = msg.get("body", "")
        if not draft:
            return
        is_cust = bool(trigger.get("customer_id")) or trigger.get("scope") == "customer"

        candidates = []
        # previous curated body competes on equal footing — score can only improve
        if prev and prev.get("body"):
            candidates.append((prev["body"], prev.get("send_as")))
        for temp in TEMPS:
            llm_refiner.set_temp(temp)
            try:
                body, send_as = await gen_candidate(
                    trigger, merchant, category, customer, decision, draft, is_cust)
            except Exception as e:
                print(f"  [{tid}] gen@{temp} failed: {e!r}", flush=True)
                body, send_as = None, None
            if body and body not in [c[0] for c in candidates]:
                candidates.append((body, send_as))

        if not candidates:
            print(f"  [{tid}] NO candidates — will use live path", flush=True)
            return

        best_body, best_send_as, best_score = None, None, -1.0
        for body, send_as in candidates:
            score, _ = await score_candidate(body, trigger, merchant, category)
            if score > best_score:
                best_body, best_send_as, best_score = body, send_as, score

        results[tid] = {
            "payload_sha": message_cache.payload_sha(trigger),
            "body": best_body,
            "send_as": best_send_as,
            "score": round(best_score, 1),
            "kind": trigger.get("kind", ""),
        }
        print(f"  [{tid}] {trigger.get('kind','')}: {len(candidates)} cands, "
              f"best {best_score:.1f}/50", flush=True)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", type=str, default="")
    ap.add_argument("--rescore-below", type=float, default=0.0,
                    help="re-curate cached entries whose stored score is below this")
    args = ap.parse_args()

    cats, merchants, customers, triggers = load_dataset()
    print(f"dataset: {len(cats)} cats, {len(merchants)} merchants, "
          f"{len(customers)} customers, {len(triggers)} triggers", flush=True)

    existing = {}
    if OUT.exists():
        existing = json.load(open(OUT))
    results = dict(existing)

    only = set(args.only.split(",")) if args.only else None
    todo = []
    for tid, trg in triggers.items():
        if only and tid not in only:
            continue
        prev = existing.get(tid)
        if prev and not only:
            if prev.get("payload_sha") == message_cache.payload_sha(trg) and \
               prev.get("score", 0) >= args.rescore_below:
                continue  # already curated well
        m = merchants.get(trg.get("merchant_id", ""))
        if not m:
            continue
        cat = cats.get(m.get("category_slug", ""), {})
        cust = customers.get(trg.get("customer_id")) if trg.get("customer_id") else None
        todo.append((tid, trg, m, cat, cust, prev))
        if args.limit and len(todo) >= args.limit:
            break

    print(f"curating {len(todo)} triggers...", flush=True)
    sem = asyncio.Semaphore(CONCURRENCY)
    tasks = [curate_one(tid, trg, m, cat, cust, results, sem, prev=prev)
             for tid, trg, m, cat, cust, prev in todo]
    for i in range(0, len(tasks), 12):
        await asyncio.gather(*tasks[i:i+12])
        OUT.parent.mkdir(parents=True, exist_ok=True)
        json.dump(results, open(OUT, "w"), ensure_ascii=False, indent=1)
        print(f"— saved {len(results)} entries —", flush=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    json.dump(results, open(OUT, "w"), ensure_ascii=False, indent=1)
    scores = [r["score"] for r in results.values() if r.get("score")]
    if scores:
        print(f"\nDONE: {len(results)} curated, self-judge avg {sum(scores)/len(scores):.1f}/50, "
              f"min {min(scores):.1f}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
