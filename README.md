# Fleek Acquisition Pipeline Agent

Our BDR pipeline agent. Every morning it reads the lead spreadsheet, decides who our reps contact today, and writes the actual messages — Instagram DMs for resellers, emails and call notes for physical stores. It tracks state between runs so new leads are picked up automatically and no one gets messaged twice.

---

## Live dashboard

The latest dashboard is published automatically at:

**https://noah-gershon.github.io/fleek-pipeline**

Every push to `main` triggers a GitHub Actions workflow that deploys `output/dashboard.html` to GitHub Pages. Run the pipeline locally, commit the updated dashboard, and push — the live URL reflects the new runsheet within a minute or two. No manual upload needed.

---

## Setup

```bash
pip install -r requirements.txt
```

---

## Usage

**Run on the main pipeline only:**
```bash
python pipeline/run.py --data data/pipeline.xlsx
```

**Run with the day 2 new lead drop included:**
```bash
python pipeline/run.py --data data/pipeline.xlsx --include-day2
```

Each run prints a terminal summary and saves two files to `output/`:
- `runsheet_YYYY-MM-DD.csv` — the full prioritised list for the BDR team
- `dashboard_YYYY-MM-DD.html` — open in any browser for the visual view

---

## Running it each morning

Drop the latest Excel export into `data/`, then run the command above. If we have a new lead batch from the second drop, add `--include-day2`. The agent will merge, deduplicate, score, and draft everything — the whole run takes under 10 seconds. Open the HTML dashboard in your browser and work through the DMs Today tab first (these are the top 40 Instagram DMs, already drafted), then Store Outreach, then check the Re-engage panel for any warm conversations that have gone quiet. Hand the runsheet CSV to whoever is tracking in the CRM. Don't delete `output/state.json` between runs — that's the memory that stops us double-messaging people.

---

## How it works

- **ingest.py** — Loads the Excel export, normalises every messy value (handles, stage names, dates, spend figures, phone numbers), removes duplicates, and flags malformed emails. Nothing reaches the rest of the pipeline without passing through here.
- **classify.py** — Classifies each lead as `reseller` (Instagram/marketplace seller who gets a DM) or `store` (physical shop who gets an email, call, or visit). Uses the actual row data rather than just the source label, because our source labels aren't always consistent.
- **score.py** — Ranks reseller leads across four dimensions: revenue potential, sales velocity, how warm they already are, and whether the conversation has gone cold for 14+ days (the staleness bonus). Our top 40 get `dm_today = True`. Store leads get a separate visit priority score grouped by city.
- **actions.py** — For every active lead, determines the next action and writes the actual message draft. DMs stay under 300 characters. Store emails are 3 short paragraphs. If there's an objection in `last_inbound_text`, the draft acknowledges it rather than ignoring it.
- **state.py** — Writes and reads `output/state.json`, our persistent record of which leads have already been contacted. This is what makes it an agent: tomorrow's run remembers who we messaged today. New leads flow in automatically without any manual merging.
- **run.py** — The entry point. Chains all modules, prints the terminal summary, saves the CSV runsheet and HTML dashboard.

---

## How scoring works

Reseller leads are scored out of 100 across four dimensions. The top 40 by score get `dm_today = True` and fill today's Instagram DM slots.

| Signal | Max pts | What it measures |
|---|---|---|
| `est_monthly_spend_gbp` | 30 | Revenue upside — normalised so the highest spender scores 30, everyone else scales proportionally |
| `sales_velocity_30d` | 30 | How fast they already move product — a proxy for intent and operational readiness |
| Stage premium | 5–20 | Relationship warmth: `warm` = 20, `contacted` = 15, `negotiating` = 10, `new` = 5 |
| Staleness bonus | 20 | Added if `warm` or `contacted` and silent for 14+ days — re-engaging a fizzled warm lead is almost always higher ROI than a cold outreach |

Store leads are scored out of 80 for visit prioritisation (not DM slots):

| Signal | Max pts | What it measures |
|---|---|---|
| `est_monthly_spend_gbp` | 50 | Deal size dominates for stores — visit ROI is driven by ticket size, not throughput |
| Stage premium | 10–30 | Same logic as resellers but higher absolute values, reflecting the longer store sales cycle |

All weights live in the `SCORING_WEIGHTS` dict at the top of `score.py`. **These are our starting hypothesis — recalibrate after 30 days based on which scored leads actually converted.**

---

## Agent design

A script runs, produces output, and forgets. Our agent has three additional properties: **state** (it remembers what it did), **a loop** (it runs again tomorrow on new data without duplication), and **decision logic** (it applies rules to decide what to do, not just what to display).

This pipeline has all three:

1. **State** — `state.json` persists `contacted_ids` across runs. Run it again tomorrow and no one gets double-messaged.
2. **Loop** — `--include-day2` merges new leads before deduplication, so the second run automatically picks them up without any manual merging.
3. **Decision logic** — The scoring formula, stage machine, and objection detection are all decisions that would otherwise require a rep to make manually for every lead, every day.

The result: our BDRs run one command and get a prioritised, ready-to-send message queue — not a report they then have to interpret.

---

*Maintained by the Fleek GTM acquisition team.*
