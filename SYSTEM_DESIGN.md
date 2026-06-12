# System Design — Acquisition Pipeline Agent

## How the agent loop works

One command runs every morning and produces our prioritised action list for the day. Here is the full flow:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                      ACQUISITION PIPELINE AGENT                         │
│                                                                         │
│  ┌──────────┐   ┌──────────┐   ┌──────────┐   ┌──────────┐            │
│  │  Raw     │   │  Ingest  │   │ Classify │   │  Score   │            │
│  │  Excel   │──▶│          │──▶│          │──▶│          │            │
│  │  export  │   │ Clean &  │   │ Reseller │   │ Rank by  │            │
│  │          │   │ dedupe   │   │ or store?│   │ value +  │            │
│  └──────────┘   └──────────┘   └──────────┘   │ staleness│            │
│                                                └────┬─────┘            │
│                                                     │                  │
│  ┌──────────┐   ┌──────────┐   ┌──────────┐        │                  │
│  │  Output  │   │  State   │   │ Actions  │        │                  │
│  │          │◀──│          │◀──│          │◀───────┘                  │
│  │ Runsheet │   │ Track    │   │ Draft    │                            │
│  │ Dashboard│   │ who was  │   │ messages │                            │
│  │ (HTML)   │   │ contacted│   │ per lead │                            │
│  └──────────┘   └──────────┘   └──────────┘                            │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘

  ┌──────────────────────────────────────────────────────────────────┐
  │  WHERE OUR REPS STAY IN THE LOOP                                 │
  │                                                                  │
  │  ● Approving and sending DMs (Instagram's terms require this)    │
  │  ● Doing the actual store visits and face-to-face conversations  │
  │  ● Handling objections, negotiating terms, closing deals         │
  │  ● Deciding whether a "closed lost" lead is worth re-opening     │
  └──────────────────────────────────────────────────────────────────┘

  ┌──────────────────────────────────────────────────────────────────┐
  │  WHAT THE AGENT HANDLES WITHOUT HUMAN INPUT                      │
  │                                                                  │
  │  ● Message drafting — every DM and email written to spec         │
  │  ● Lead prioritisation — scoring runs without manual review      │
  │  ● Deduplication — same lead from two sources merged cleanly     │
  │  ● Re-engage detection — silent warm leads surfaced daily        │
  │  ● City batching — store visits grouped by geography             │
  └──────────────────────────────────────────────────────────────────┘
```

---

## Why this is an agent, not a script

**State and memory.** A script runs, produces output, and forgets everything. Our pipeline agent remembers. After each run, it writes a `state.json` file recording which leads were contacted today. The next morning, it reads that file before doing anything else — so it never drafts a message to someone already approached yesterday or last week. That persistent memory is what makes this an agent rather than a one-shot automation.

**The decision loop.** The agent does not just transform data — it makes decisions at each stage. Should this lead get a DM or an email? Is the conversation warm enough to push for a close, or does it need a softer follow-up? Has this lead gone quiet long enough that re-engaging is higher priority than a cold new contact? Each of those is a conditional decision baked into the logic, not a fixed formula. The pipeline runs every day and each time it reasons about the current state of every lead.

**Idempotency.** Running our pipeline twice on the same data produces the same result. Deduplication ensures the same lead appearing in two spreadsheet tabs is merged into one. State tracking ensures a lead already contacted is marked `skip_today`, not messaged again. There is no "oops, sent that twice" failure mode — which is what makes it safe to put on a daily schedule and hand to the team without babysitting it.

---

## What the next layer looks like

We have agreed on three integrations that would make the pipeline fully continuous. None of them require changes to the core agent logic — they plug in at defined seams.

**Lead enrichment sits upstream of `ingest.py`.** Right now, leads arrive with whatever data was manually captured — sometimes a handle, sometimes an email, sometimes neither. An enrichment layer (Apify for Instagram scraping, Clearbit or Apollo for business data, Google Maps API for store contacts) fills those gaps automatically before the pipeline even starts cleaning. The ingest module receives richer rows and scoring becomes more accurate immediately, because more signals are available.

**CRM sync sits downstream of `state.py`.** After `state.py` writes `state.json`, the same data gets pushed directly to our CRM (HubSpot, Salesforce, or Notion). Every lead contacted, every stage change, every pipeline value estimate — written back automatically. This closes the loop between what the agent outputs and the record of truth our team actually works from. No manual data entry, no spreadsheet drift.

**An AI grading API plugs into `score.py`.** Our current scoring uses structured signals — follower counts, spend estimates, days since last contact. The next version passes actual conversation history (DM threads, email replies) to a language model and asks it to grade lead quality: is this person genuinely interested, or just being polite? That grading score slots directly into `score.py` as an additional input alongside the existing numeric signals, improving prioritisation without changing anything else downstream.

---

## Scaling to 30,000 leads

Our pipeline architecture was built with this in mind. Nothing breaks at scale.

Every step in the loop is automated. There are no manual decisions between loading the data and producing the runsheet. Scaling from our current lead volume to 30,000 means the same code runs on a larger DataFrame. Deduplication, scoring, message drafting, and state tracking all operate row by row. Compute time increases linearly; the logic does not change.

The 40 DM cap is a platform constraint, not a pipeline constraint. Instagram limits any single account to roughly 40 outbound DMs per day. At 30,000 leads, we add accounts — one per city, or one per market (UK, US, EU). The pipeline already outputs a `city_cluster` column and a Visit Planner tab precisely so leads can be segmented geographically. Each regional account runs the same pipeline against its own lead slice, with independent state tracking.

The one thing that changes upstream is lead sourcing. At our current volume, a manual export is fine. At 30,000, sourcing needs to be automated — scrapers, enrichment APIs, or data partnerships feeding the pipeline directly. Once leads are flowing in continuously, the rest of the system handles them without modification.

---

## Roadmap

**v2 message generation via LLM API (`actions.py`).** The current message drafting functions use personalised string templates — fast and deterministic, but capped in quality. v2 replaces them with a Claude API call: full lead context (stage, score reason, last inbound text, objection flag, city, product signals) is passed as a structured prompt and the model returns a ready-to-send message. No changes required anywhere else in the pipeline — the swap is entirely contained inside `actions.py`.

**Scoring weight recalibration after 30 days of conversion data.** The current scoring weights in `score.py` (follower count, spend estimate, staleness, engagement signals) were set from first principles. Once we have 30 days of conversion outcomes — which leads actually bought, at what value — we can measure which signals actually predicted conversion and adjust the weights accordingly. This is a one-time recalibration per market, then repeated quarterly.

**CRM sync downstream of `state.py`.** After `state.py` writes `state.json`, the same contact and stage data should be pushed directly to the team's CRM (HubSpot, Salesforce, or Notion). This closes the loop between pipeline output and the record of truth the team works from daily — no manual entry, no spreadsheet drift. The integration point is clean: a new module called after `update_state()` in `run.py`, reading the same DataFrame.
