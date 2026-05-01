# magicpin Vera AI Challenge — Submission

## Quick Start

```bash
pip install -r requirements.txt
# Optional: set ANTHROPIC_API_KEY in .env for LLM refinement
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

Test with judge simulator:
```bash
export BOT_URL=http://localhost:8080
python judge_simulator.py
```

---

## Architecture

```
Request → Route → Decision Engine (rule-based, deterministic)
                        ↓
               Message Builder (templates, always runs)
                        ↓
              LLM Refiner (optional, temp=0, phrasing only)
                        ↓
                    Response
```

### Key files

| File | Purpose |
|---|---|
| `app/core/decision_engine.py` | **Rule-based logic** — determines WHAT to say for each trigger type |
| `app/core/message_builder.py` | **Template engine** — formats high-quality messages using real context data |
| `app/core/reply_handler.py` | **Conversation handler** — intent detection, auto-reply detection, graceful exits |
| `app/core/composer.py` | **Orchestrator** — calls decision + builder + optional LLM refine |
| `app/core/state_store.py` | Thread-safe in-memory store with versioning |

---

## Decision Logic

The system is a **hybrid rule-based + optional LLM** architecture:

### Step 1 — Rule-based decision (always runs, deterministic)

For each trigger kind, a specific handler extracts the most relevant facts:

| Trigger | Key anchor | Compulsion lever |
|---|---|---|
| `perf_dip` | CTR vs peer median → missed leads count | Loss aversion |
| `perf_spike` | % spike + view count | Curiosity + opportunity |
| `research_digest` | Trial N + % finding + source citation | Reciprocity + curiosity |
| `recall_due` | Months since last visit + specific slots | Effort externalization |
| `festival_upcoming` | Days away + competitor activity | Social proof + urgency |
| `dormant_with_vera` | Views count + lapsed customer count | Curiosity |
| `review_theme_emerged` | Theme mention count + current rating | Loss aversion |
| `milestone_reached` | Milestone value + locality percentile | Reciprocity |

### Step 2 — Template message construction (always runs)

Each trigger type has a category-aware template that:
- Uses the merchant's real numbers from context
- Applies the right voice (peer/clinical for dentists, warm for salons)
- Uses Hindi-English mix where merchant language = "hi"
- Ends with a single binary CTA

### Step 3 — LLM phrasing refinement (optional, only if ANTHROPIC_API_KEY set)

If an API key is present, Claude (temp=0) refines the phrasing WITHOUT changing:
- Any numbers or percentages
- Source citations
- CTAs

Templates already score 8+/10. LLM refinement targets 9+/10.

---

## Why Hybrid?

**Pure LLM risks**: hallucinated numbers, changed CTAs, non-deterministic output, slow.

**Pure templates**: deterministic and fast, but can sound formulaic.

**Hybrid**: deterministic logic + real data extraction guarantees correctness; LLM optionally improves naturalness without touching facts.

---

## Reply Handling

The system handles 5 intent classes:

1. **Auto-reply** — detected from content patterns (e.g., "Thank you for contacting us"). Immediate `action: "end"` — no turns burned.
2. **YES / commitment** — switches to action mode immediately, confirms what's being done.
3. **NO** — polite exit, no re-qualification.
4. **Question** — brief answer + redirect to original CTA.
5. **Abuse/hostile** — polite `action: "end"`.

**Anti-repetition**: Each conversation tracks sent bodies. The bot never sends the same message twice in a conversation.

---

## What would higher context have helped with?

1. **Merchant pricing history** — knowing what prices worked before would improve offer recommendations.
2. **Competitor data** — concrete competitor names and offers instead of generic social proof.
3. **Customer booking slots** — real availability data for recall triggers.
4. **Campaign performance history** — which offer types converted best for each merchant.

---

## Tradeoffs

| Decision | Tradeoff |
|---|---|
| In-memory state | Fast lookups, no persistence across restarts (acceptable for test window) |
| Suppression by key | Prevents duplicate sends, but also prevents retries after context updates (mitigated by version-based refresh) |
| Template-first approach | Guaranteed correctness > optional polish from LLM |
| Single conversation per trigger | Prevents spam; judge can force follow-ups via tick |
