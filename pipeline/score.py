"""
score.py — Score and rank leads to decide who gets one of today's finite slots.

There are only 40 Instagram DM slots per day. This module decides who fills them.
It also ranks store leads so visits can be batched by city.

The scoring deliberately weights two things above everything else:
1. Money potential (est_monthly_spend_gbp, sales_velocity_30d)
2. Staleness — a warm conversation that has gone quiet for 14+ days is almost
   always more valuable to re-engage than a cold new lead, because trust is
   already established.
"""

import logging
import pandas as pd
import numpy as np
from datetime import datetime

logger = logging.getLogger(__name__)

DM_SLOTS = 40  # Instagram DM budget per day

# ── Scoring weights ───────────────────────────────────────────────────────────
# These weights are our starting hypothesis — recalibrate after 30 days based
# on which scored leads actually converted.
SCORING_WEIGHTS = {
    # Resellers — scores sum to a max of 100 pts; top DM_SLOTS get dm_today=True

    # Revenue upside: normalised across all leads so the highest spender gets
    # the full 30 pts and everyone else scales proportionally.
    "reseller_spend_max":     30,   # est_monthly_spend_gbp

    # Sales velocity: how fast they already move product — a proxy for intent.
    "reseller_velocity_max":  30,   # sales_velocity_30d

    # Stage premium: rewards leads where a relationship already exists.
    "reseller_stage": {
        "warm":        20,  # conversation has shown genuine interest
        "contacted":   15,  # we've reached out, no reply or early stage
        "negotiating": 10,  # deep in it but stalled — nudge, don't burn
        "new":          5,  # cold, no prior contact
    },

    # Staleness bonus: a warm or contacted lead that has gone quiet for
    # staleness_days is almost always higher ROI to re-engage than a cold new
    # lead — trust is already established.
    "reseller_staleness_bonus": 20,  # pts added when silence threshold is met
    "reseller_staleness_days":  14,  # days of silence that triggers the bonus

    # Stores — scores sum to a max of 80 pts; ranked for city-batched visits

    # Spend potential is weighted much higher for stores than velocity because
    # visit ROI is dominated by deal size, not throughput.
    "store_spend_max":  50,  # est_monthly_spend_gbp

    # Stage premium: mirrors reseller logic but at higher absolute values to
    # reflect the longer sales cycle and higher ticket size of store deals.
    "store_stage": {
        "warm":        30,
        "contacted":   20,
        "negotiating": 15,
        "new":         10,
    },
}
# ─────────────────────────────────────────────────────────────────────────────

_STAGE_LABELS = {
    "warm": "warm stage",
    "contacted": "contacted",
    "negotiating": "negotiating",
    "new": "new lead",
    "closed_won": "closed won",
    "closed_lost": "closed lost",
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _normalise_col(series: pd.Series, max_points: float) -> pd.Series:
    """Min-max normalise a series to [0, max_points]. NaN / 0 → 0 pts."""
    s = pd.to_numeric(series, errors="coerce").fillna(0)
    col_max = s.max()
    if col_max == 0:
        return pd.Series([0.0] * len(s), index=series.index)
    return (s / col_max) * max_points


def _safe_float(val) -> float:
    """Return float, treating None / NaN / non-numeric as 0.0."""
    if val is None:
        return 0.0
    try:
        f = float(val)
        return f if f == f else 0.0  # f != f is True only for NaN
    except (TypeError, ValueError):
        return 0.0


def _stage_score_reseller(stage: str) -> float:
    return float(SCORING_WEIGHTS["reseller_stage"].get(stage, 5))


def _stage_score_store(stage: str) -> float:
    return float(SCORING_WEIGHTS["store_stage"].get(stage, 10))


def _staleness_bonus(row, today: datetime) -> float:
    """
    Bonus pts if the lead has gone quiet for staleness_days AND is warm/contacted.
    These are the high-value fizzled conversations — re-engaging them is the
    highest-ROI action a BDR can take.
    """
    if row["stage"] not in ("warm", "contacted"):
        return 0.0
    bonus = float(SCORING_WEIGHTS["reseller_staleness_bonus"])
    threshold = SCORING_WEIGHTS["reseller_staleness_days"]
    ltd = row["last_touch_date"]
    if ltd is None or (isinstance(ltd, float) and pd.isna(ltd)):
        return bonus
    try:
        return bonus if (today - pd.Timestamp(ltd)).days >= threshold else 0.0
    except Exception:
        return 0.0


def _reason_reseller(row, vel_pts: float, spend_pts: float, today: datetime) -> str:
    """
    Plain-English one-liner explaining why this reseller scored where it did.
    E.g. "High velocity (120 sales/mo) + warm stage + 18 days since last touch."
    """
    parts = []

    vel = _safe_float(row.get("sales_velocity_30d"))
    if vel_pts >= 20:
        parts.append(f"High velocity ({vel:.0f} sales/mo)")
    elif vel_pts >= 5:
        parts.append(f"Velocity {vel:.0f} sales/mo")

    spend = _safe_float(row.get("est_monthly_spend_gbp"))
    if spend_pts >= 20:
        parts.append(f"High spend (£{spend:,.0f}/mo)")
    elif spend_pts >= 5:
        parts.append(f"Spend £{spend:,.0f}/mo")

    stage = str(row.get("stage", "new"))
    parts.append(_STAGE_LABELS.get(stage, stage))

    if stage in ("warm", "contacted"):
        ltd = row.get("last_touch_date")
        if ltd is None or (isinstance(ltd, float) and pd.isna(ltd)):
            parts.append("no contact date on record")
        else:
            try:
                delta = (today - pd.Timestamp(ltd)).days
                if delta >= 14:
                    parts.append(f"{delta} days since last touch")
            except Exception:
                pass

    return (" + ".join(parts) + ".") if parts else "No scoring signals available."


def _reason_store(row, spend_pts: float) -> str:
    """Plain-English one-liner for a store lead's visit priority."""
    parts = []

    spend = _safe_float(row.get("est_monthly_spend_gbp"))
    if spend_pts >= 33:        # ≥ 66% of max (normalised to 50)
        parts.append(f"High spend (£{spend:,.0f}/mo)")
    elif spend_pts >= 17:      # ≥ 34%
        parts.append(f"Spend potential (£{spend:,.0f}/mo)")

    stage = str(row.get("stage", "new"))
    parts.append(_STAGE_LABELS.get(stage, stage))

    city = str(row.get("city") or "").strip()
    if city and city not in ("nan", ""):
        parts.append(f"based in {city.title()}")

    return (" + ".join(parts) + ".") if parts else "No scoring signals available."


# ── Main scoring functions ────────────────────────────────────────────────────

def score_resellers(df: pd.DataFrame, today: datetime = None) -> pd.DataFrame:
    """
    Score reseller leads and mark the top DM_SLOTS as dm_today = True.

    Adds columns: priority_score, dm_today, score_reason (for all rows).
    """
    if today is None:
        today = datetime.now()

    resellers = df[
        (df["channel_type"] == "reseller") &
        (~df["stage"].isin(["closed_won", "closed_lost"]))
    ].copy()

    # Initialise columns on the full df; store rows and closed rows get defaults
    df = df.copy()
    df["priority_score"] = np.nan
    df["dm_today"] = False
    df["score_reason"] = ""

    if resellers.empty:
        logger.warning("No scoreable reseller leads found")
        return df

    resellers["_vel_pts"]   = _normalise_col(resellers["sales_velocity_30d"],    SCORING_WEIGHTS["reseller_velocity_max"])
    resellers["_spend_pts"] = _normalise_col(resellers["est_monthly_spend_gbp"], SCORING_WEIGHTS["reseller_spend_max"])
    resellers["_stage_pts"] = resellers["stage"].apply(_stage_score_reseller)
    resellers["_stale_pts"] = resellers.apply(lambda r: _staleness_bonus(r, today), axis=1)

    resellers["priority_score"] = (
        resellers["_vel_pts"] +
        resellers["_spend_pts"] +
        resellers["_stage_pts"] +
        resellers["_stale_pts"]
    ).clip(0, 100).round(2)

    # Generate score reasons while component scores are available
    vel_pts_map   = resellers["_vel_pts"].to_dict()
    spend_pts_map = resellers["_spend_pts"].to_dict()

    resellers["score_reason"] = resellers.apply(
        lambda row: _reason_reseller(
            row, vel_pts_map[row.name], spend_pts_map[row.name], today
        ),
        axis=1,
    )

    resellers = resellers.drop(columns=["_vel_pts", "_spend_pts", "_stage_pts", "_stale_pts"])
    resellers = resellers.sort_values("priority_score", ascending=False)

    top_ids = set(resellers.head(DM_SLOTS)["lead_id"].tolist())

    score_map  = resellers.set_index("lead_id")["priority_score"].to_dict()
    reason_map = resellers.set_index("lead_id")["score_reason"].to_dict()

    df["priority_score"] = df["lead_id"].map(score_map)
    df["dm_today"]       = df["lead_id"].isin(top_ids)
    df["score_reason"]   = df["lead_id"].map(reason_map).fillna("")

    logger.info(
        "Scored %d reseller leads. Top %d flagged dm_today=True. "
        "Score range: %.1f – %.1f",
        len(resellers), min(DM_SLOTS, len(top_ids)),
        resellers["priority_score"].min(),
        resellers["priority_score"].max(),
    )

    return df


def score_stores(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add visit_priority (0-80), city_cluster, and score_reason columns to
    store leads so field visits can be batched geographically.
    """
    stores = df[df["channel_type"] == "store"].copy()

    df = df.copy()
    if "visit_priority" not in df.columns:
        df["visit_priority"] = np.nan
    if "city_cluster" not in df.columns:
        df["city_cluster"] = None
    if "score_reason" not in df.columns:
        df["score_reason"] = ""

    if stores.empty:
        return df

    stores["_spend_pts"] = _normalise_col(stores["est_monthly_spend_gbp"], SCORING_WEIGHTS["store_spend_max"])
    stores["_stage_pts"] = stores["stage"].apply(_stage_score_store)
    stores["visit_priority"] = (stores["_spend_pts"] + stores["_stage_pts"]).round(2)
    stores["city_cluster"] = (
        stores["city"].fillna("unknown").str.strip().str.lower()
    )

    spend_pts_map = stores["_spend_pts"].to_dict()
    stores["score_reason"] = stores.apply(
        lambda row: _reason_store(row, spend_pts_map[row.name]),
        axis=1,
    )

    stores = stores.drop(columns=["_spend_pts", "_stage_pts"])

    visit_map  = stores.set_index("lead_id")["visit_priority"].to_dict()
    city_map   = stores.set_index("lead_id")["city_cluster"].to_dict()
    reason_map = stores.set_index("lead_id")["score_reason"].to_dict()

    df["visit_priority"] = df["lead_id"].map(visit_map)
    df["city_cluster"]   = df["lead_id"].map(city_map)

    # Only overwrite score_reason for store rows (preserve reseller reasons)
    store_reasons = df["lead_id"].map(reason_map)
    df.loc[store_reasons.notna(), "score_reason"] = store_reasons[store_reasons.notna()]

    logger.info(
        "Scored %d store leads across %d cities",
        len(stores),
        stores["city_cluster"].nunique(),
    )

    return df


def flag_reengage(df: pd.DataFrame, today: datetime = None) -> pd.DataFrame:
    """
    Add a 'reengage_today' boolean column.

    True when stage is warm or contacted AND last_touch_date is 14+ days ago
    (or missing entirely). Applies to all lead types — not just resellers.
    Closed leads are always False.
    """
    if today is None:
        today = datetime.now()

    df = df.copy()
    closed = df["stage"].isin(["closed_won", "closed_lost"])

    def _stale(row) -> bool:
        if row.get("stage") not in ("warm", "contacted"):
            return False
        ltd = row.get("last_touch_date")
        if ltd is None or (isinstance(ltd, float) and pd.isna(ltd)):
            return True
        try:
            return (today - pd.Timestamp(ltd)).days >= 14
        except Exception:
            return False

    df["reengage_today"] = False
    df.loc[~closed, "reengage_today"] = df.loc[~closed].apply(_stale, axis=1)

    count = int(df["reengage_today"].sum())
    logger.info("%d leads flagged for re-engagement today", count)

    return df
