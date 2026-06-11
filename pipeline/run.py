"""
run.py — Main entry point. Chains all modules and outputs the runsheet + dashboard.

Usage:
  python pipeline/run.py --data data/Fleek_-_Acquisition_Case_Study_-_Pipeline_Data.xlsx
  python pipeline/run.py --data data/...xlsx --include-day2
"""

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

# Ensure the project root is on the path when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.ingest import load_pipeline
from pipeline.classify import classify_leads
from pipeline.score import score_resellers, score_stores, flag_reengage
from pipeline.actions import determine_actions
from pipeline.state import apply_state, update_state
from pipeline.dashboard import build_dashboard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("output")
RUNSHEET_COLS = [
    "lead_id", "channel_type", "handle", "store_name", "stage",
    "next_action", "message_channel", "message_draft",
    "priority_score", "visit_priority", "city_cluster",
    "score_reason", "pipeline_value_gbp",
    "dm_today", "reengage_today", "dual_channel",
    "skip_today", "already_handled", "source_tab",
]


def main():
    parser = argparse.ArgumentParser(description="Fleek pipeline agent")
    parser.add_argument("--data", required=True, help="Path to the pipeline Excel file")
    parser.add_argument("--include-day2", action="store_true",
                        help="Also load the new_drop_day2 sheet")
    args = parser.parse_args()

    today = date.today()
    today_str = today.isoformat()

    OUTPUT_DIR.mkdir(exist_ok=True)

    print("\n── Fleek Pipeline Agent ──────────────────────────────────────────────")

    # 1. Ingest
    df = load_pipeline(args.data, include_day2=args.include_day2)
    raw_count = df.attrs.get("raw_count", len(df))
    dupes_removed = df.attrs.get("duplicates_removed", 0)
    print(f"✓ Loaded {raw_count} leads ({dupes_removed} duplicates removed)")

    # 2. Classify
    df = classify_leads(df)
    reseller_count = (df["channel_type"] == "reseller").sum()
    store_count = (df["channel_type"] == "store").sum()
    print(f"✓ {reseller_count} resellers / {store_count} stores")

    # 3. Score
    today_dt = datetime.combine(today, datetime.min.time())
    df = score_resellers(df, today=today_dt)
    df = score_stores(df)
    df = flag_reengage(df, today=today_dt)

    # Derived column: estimated annual pipeline value per lead
    df["pipeline_value_gbp"] = df["est_monthly_spend_gbp"] * 12

    # 4. Actions
    df = determine_actions(df)

    # 5. State — apply before final counts so skip_today is respected
    df, state = apply_state(df)

    # Build summary counts (honouring skip_today)
    active_dms = df[(df["dm_today"] == True) & (~df["skip_today"])].shape[0]
    store_emails = df[
        (df["channel_type"] == "store") &
        (df["message_channel"] == "email") &
        (~df["stage"].isin(["closed_won", "closed_lost"])) &
        (~df["skip_today"])
    ].shape[0]
    call_count = df[
        (df["message_channel"] == "call") & (~df["skip_today"])
    ].shape[0]
    reengage_count = int(df["reengage_today"].sum())
    dual_channel_count = int(df["dual_channel"].sum()) if "dual_channel" in df.columns else 0

    active_mask = ~df["stage"].isin(["closed_won", "closed_lost"])
    total_pipeline_value = float(df.loc[active_mask, "pipeline_value_gbp"].sum())

    print(f"✓ {active_dms} DMs queued for today")
    print(f"✓ {store_emails} store emails queued")
    print(f"✓ {call_count} call notes generated")
    print(f"✓ {reengage_count} warm leads gone quiet — re-engage today")
    print(f"✓ {dual_channel_count} dual-channel leads (DM + email sequence)")
    print(f"✓ £{total_pipeline_value:,.0f} in estimated annual pipeline value across active leads")

    # 6. Save runsheet CSV
    runsheet_path = OUTPUT_DIR / f"runsheet_{today_str}.csv"
    # Only include columns that actually exist in the dataframe
    cols_present = [c for c in RUNSHEET_COLS if c in df.columns]
    df[cols_present].to_csv(runsheet_path, index=False)
    print(f"✓ Runsheet saved to {runsheet_path}")

    # 7. Save dashboard HTML
    dashboard_path = OUTPUT_DIR / f"dashboard_{today_str}.html"
    build_dashboard(df, dashboard_path, today_str, pipeline_value_total=total_pipeline_value)
    print(f"✓ Dashboard saved to {dashboard_path}")

    # 8. Update state for next run
    update_state(df, state)

    print("─────────────────────────────────────────────────────────────────────\n")


if __name__ == "__main__":
    main()
