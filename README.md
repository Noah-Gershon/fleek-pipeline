# Fleek Pipeline Agent

A sales agent that reads a messy Excel pipeline every morning, decides who to contact today, and drafts the actual messages — Instagram DMs for resellers, emails and call notes for physical stores. It tracks state between runs so new leads are picked up automatically and no one gets messaged twice.

Built as part of a job application to demonstrate commercial product thinking combined with working engineering.

---

## Setup

```bash
pip install -r requirements.txt
```

---

## Usage

**Run on the main pipeline only:**
```bash
python pipeline/run.py --data data/Fleek_-_Acquisition_Case_Study_-_Pipeline_Data.xlsx
```

**Run with the day 2 new lead drop included:**
```bash
python pipeline/run.py --data data/Fleek_-_Acquisition_Case_Study_-_Pipeline_Data.xlsx --include-day2
```

On each run the agent prints a terminal summary and saves two files to `output/`:
- `runsheet_YYYY-MM-DD.csv` — the full prioritised list for the BDR team
- `dashboard_YYYY-MM-DD.html` — open in any browser for the visual view

---

## How it works

- **ingest.py** — Loads both Excel tabs, normalises every messy value (handles, stage names, dates, spend figures, phone numbers), removes duplicates, and flags malformed emails. Nothing reaches the rest of the pipeline without passing through here.
- **classify.py** — Classifies each lead as `reseller` (Instagram/marketplace seller who gets a DM) or `store` (physical shop who gets an email, call, or visit). Uses the actual row data rather than just the source label.
- **score.py** — Ranks reseller leads across four dimensions: revenue potential, sales velocity, how warm they already are, and whether the conversation has gone cold for 14+ days (the staleness bonus). The top 40 get `dm_today = True`. Store leads get a separate visit priority score grouped by city.
- **actions.py** — For every active lead, determines the next action and writes the actual message draft. DMs stay under 300 characters. Store emails are 3 short paragraphs. Objections in `last_inbound_text` are acknowledged rather than ignored.
- **state.py** — Writes and reads `output/state.json`, a persistent record of which leads have already been contacted. This is what makes the tool an agent: on the next run it remembers who it already messaged and skips them. New leads flow in automatically.
- **run.py** — The entry point. Chains all modules, prints the terminal summary, saves the CSV runsheet and HTML dashboard.

---

## Agent design

A script runs, produces output, and forgets. An agent has three additional properties: **state** (it remembers what it did), **a loop** (it can run again tomorrow on new data without duplication), and **decision logic** (it applies rules to decide what to do, not just what to display).

This pipeline has all three:

1. **State** — `state.json` persists `contacted_ids` across runs. Run it again tomorrow and no one gets double-messaged.
2. **Loop** — `--include-day2` merges new leads before deduplication, so the second run automatically picks them up without any manual merging.
3. **Decision logic** — The scoring formula, stage machine, and objection detection are all rule-based decisions that would otherwise require a human to make manually for 265 leads every day.

The result is a tool a BDR team can run every morning in 5 seconds and get a prioritised, ready-to-send message queue — not a report they then have to interpret.
