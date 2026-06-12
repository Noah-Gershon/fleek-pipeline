"""
state.py — Persistent state that makes this an agent, not a one-off script.

Every time the pipeline runs it reads a state.json file and writes it back
with any new IDs. This is what prevents the same lead getting messaged twice
on consecutive days, and what lets new leads (from new_drop_day2) flow through
automatically when they arrive.

state.json structure:
{
  "last_run": "2026-03-01",
  "contacted_ids": ["L0003", "L0044", ...],   -- don't DM/email these today
  "processed_ids": ["L0001", "L0002", ...]    -- show in runsheet, mark handled
}

contacted_ids  = leads that have already been sent a message by this pipeline
processed_ids  = leads that have been seen by the pipeline (superset)
"""

import json
import logging
from datetime import date, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

STATE_FILE = Path("output/state.json")
SENT_FILE  = Path("output/sent_today.json")


def _merge_sent_file(state: dict) -> dict:
    """If sent_today.json exists, merge its IDs into contacted_ids then delete it."""
    if not SENT_FILE.exists():
        return state
    try:
        with SENT_FILE.open("r") as f:
            sent_ids = json.load(f)
        contacted = set(state.get("contacted_ids", []))
        new_ids = [i for i in sent_ids if i not in contacted]
        contacted.update(new_ids)
        state["contacted_ids"] = sorted(contacted)
        SENT_FILE.unlink()
        logger.info(
            "Merged %d IDs from sent_today.json into contacted_ids; file deleted",
            len(new_ids),
        )
    except (json.JSONDecodeError, IOError) as e:
        logger.warning("Could not read sent_today.json (%s) — skipping", e)
    return state


def _load_state() -> dict:
    """Load existing state, merge any sent_today.json, or return a blank state."""
    if STATE_FILE.exists():
        try:
            with STATE_FILE.open("r") as f:
                state = json.load(f)
            logger.info(
                "Loaded state from %s — %d contacted, %d processed",
                STATE_FILE,
                len(state.get("contacted_ids", [])),
                len(state.get("processed_ids", [])),
            )
            return _merge_sent_file(state)
        except (json.JSONDecodeError, IOError) as e:
            logger.warning("Could not read state file (%s) — starting fresh", e)

    return _merge_sent_file({"last_run": None, "contacted_ids": [], "processed_ids": []})


def _save_state(state: dict) -> None:
    """Write state back to disk."""
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with STATE_FILE.open("w") as f:
        json.dump(state, f, indent=2)
    logger.info("State saved to %s", STATE_FILE)


def apply_state(df):
    """
    Read existing state and annotate the DataFrame with two columns:
      skip_today     — True if this lead is already in contacted_ids
      already_handled — True if this lead has been seen before (processed_ids)

    The scoring / action modules will still run on these leads so they appear
    in the runsheet, but run.py will honour skip_today when building the final
    DM queue.
    """
    import pandas as pd

    state = _load_state()
    contacted = set(state.get("contacted_ids", []))
    processed = set(state.get("processed_ids", []))

    df = df.copy()
    df["skip_today"] = df["lead_id"].isin(contacted)
    df["already_handled"] = df["lead_id"].isin(processed)

    skipped = df["skip_today"].sum()
    if skipped > 0:
        logger.info(
            "%d leads skipped today (already in contacted_ids)", skipped
        )

    # Enforce skip: override dm_today for leads we've already contacted
    if "dm_today" in df.columns:
        df.loc[df["skip_today"], "dm_today"] = False

    return df, state


def update_state(df, state: dict) -> None:
    """
    After generating today's runsheet, record which leads were actioned.

    A lead is added to contacted_ids if:
      - dm_today is True, OR
      - message_channel is 'email' or 'call' (and stage is not closed_*)

    All leads that passed through the pipeline are added to processed_ids.
    """
    import pandas as pd

    today_str = date.today().isoformat()
    state["last_run"] = today_str

    contacted = set(state.get("contacted_ids", []))
    processed = set(state.get("processed_ids", []))

    # Add all current leads to processed
    processed.update(df["lead_id"].dropna().tolist())

    # Add today's actioned leads to contacted
    dm_ids = set(
        df[df.get("dm_today", pd.Series(False, index=df.index))]["lead_id"].dropna().tolist()
    ) if "dm_today" in df.columns else set()

    outreach_ids = set(
        df[
            df["message_channel"].isin(["email", "call"]) &
            ~df["stage"].isin(["closed_won", "closed_lost"])
        ]["lead_id"].dropna().tolist()
    ) if "message_channel" in df.columns else set()

    newly_contacted = dm_ids | outreach_ids
    contacted.update(newly_contacted)

    state["contacted_ids"] = sorted(contacted)
    state["processed_ids"] = sorted(processed)

    _save_state(state)

    logger.info(
        "State updated: %d newly contacted today, %d total contacted, %d total processed",
        len(newly_contacted),
        len(contacted),
        len(processed),
    )
