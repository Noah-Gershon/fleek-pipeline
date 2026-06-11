# System Design — Fleek Pipeline Agent

## How the agent loop works

Every morning, the pipeline runs one command and produces a prioritised action list. Here is the full flow:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         FLEEK PIPELINE AGENT                            │
│                                                                         │
│  ┌──────────┐   ┌──────────┐   ┌──────────┐   ┌──────────┐            │
│  │  Raw     │   │  Ingest  │   │ Classify │   │  Score   │            │
│  │  Excel   │──▶│          │──▶│          │──▶│          │            │
│  │  (.xlsx) │   │ Clean &  │   │ Reseller │   │ Rank by  │            │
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
  │  WHERE THE HUMAN STAYS IN THE LOOP                               │
  │                                                                  │
  │  ● Approving and sending DMs (Instagram's terms require this)    │
  │  ● Doing the actual store visits and face-to-face conversations  │
  │  ● Handling objections, negotiating terms, closing deals         │
  │  ● Deciding whether a "closed lost" lead is worth re-opening     │
  └──────────────────────────────────────────────────────────────────┘

  ┌──────────────────────────────────────────────────────────────────┐
  │  WHERE AN AI AGENT COULD FULLY AUTOMATE                          │
  │                                                                  │
  │  ● Message drafting — every DM and email written to a template   │
  │  ● Lead prioritisation — scoring runs without human input        │
  │  ● Deduplication — same lead from two sources merged cleanly     │
  │  ● Re-engage detection — silent leads surfaced automatically     │
  │  ● City batching — store visits grouped by geography             │
  └──────────────────────────────────────────────────────────────────┘
```

---

## Why this is an agent, not a script

**State and memory.** A script runs, produces output, and forgets everything. This agent remembers. After each run, it writes a `state.json` file recording which leads were contacted today. The next morning, it reads that file before doing anything else — so it never drafts a message to someone who was already approached yesterday, or last week. That persistent memory is what separates an agent from a one-shot automation.

**The decision loop.** The agent does not just transform data — it makes decisions at each stage. Should this lead get a DM or an email? Is the conversation warm enough to push for a close, or does it need a softer follow-up? Has this lead gone quiet long enough that re-engaging is higher priority than a brand new cold lead? Each of those is a conditional decision baked into the logic, not a fixed formula. The pipeline can be re-run every day and each time it reasons about the current state of every lead.

**Idempotency.** Running the pipeline twice on the same data produces the same result. Deduplication ensures the same lead appearing in two spreadsheet tabs is merged into one. State tracking ensures a lead already contacted is marked `skip_today`, not messaged again. This is what makes it safe to run on a schedule — there is no "oops, sent that twice" failure mode. A plain script has no such guarantee.

---

## What the next layer looks like

The current pipeline starts when someone pastes a spreadsheet. Three integrations would make it fully continuous:

**Lead enrichment sits upstream of `ingest.py`.** Right now, leads arrive with whatever data was manually captured — sometimes a handle, sometimes an email, sometimes neither. An enrichment layer (Apify for Instagram scraping, Clearbit or Apollo for business data, Google Maps API for store contacts) would fill those gaps automatically before the pipeline even starts cleaning. The ingest module would receive richer rows and the scoring would immediately become more accurate, because more signals are available.

**CRM sync sits downstream of `state.py`.** After `state.py` writes `state.json`, the same data could be pushed directly to a CRM (HubSpot, Salesforce, or a lightweight Notion database). Every lead contacted, every stage change, every pipeline value estimate — written back automatically. This closes the loop between the agent's output and the record of truth the sales team actually works from. No manual data entry, no spreadsheet drift.

**An AI grading API plugs into `score.py`.** The current scoring uses structured signals — follower counts, spend estimates, days since last contact. A next-generation version would pass the actual conversation history (DM thread, email replies) to a language model and ask it to grade lead quality: is this person genuinely interested, or just being polite? That grading score would slot directly into `score.py` as an additional input alongside the existing numeric signals, improving prioritisation without changing anything else in the pipeline.

---

## Scaling to 30,000 leads

Nothing in the pipeline breaks at scale — and that is a deliberate design choice.

Every step in the loop is automated. There are no manual decisions between loading the data and producing the runsheet. Scaling from 265 leads to 30,000 means the same code runs on a larger DataFrame. The deduplication, scoring, message drafting, and state tracking all operate row by row. The compute time increases linearly, but the logic does not change.

The 40 DM cap is a platform constraint, not a pipeline constraint. Instagram limits any single account to roughly 40 outbound DMs per day. At 30,000 leads, the solution is to add accounts — one per city, or one per market (UK, US, EU). The pipeline already outputs a `city_cluster` column and a Visit Planner tab precisely so leads can be segmented geographically. Each regional account runs the same pipeline against its own lead slice. The scoring, deduplication, and state tracking all work identically at that level.

The only thing that needs to change upstream is lead sourcing. At 265 leads, a manually curated spreadsheet is fine. At 30,000, that sourcing needs to be automated — scrapers, enrichment APIs, or data partnerships feeding the pipeline directly. Once leads are flowing in automatically, the rest of the system already handles them. The pipeline was designed to receive clean, structured input and act on it without human intervention in the loop — that property holds whether there are 265 rows or 300,000.
