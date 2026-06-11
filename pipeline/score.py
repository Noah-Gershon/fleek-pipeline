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


def _normalise_col(series: pd.Series, max_points: float) -> pd.Series:
    """
    Min-max normalise a series to the range [0, max_points].
    NaN and 0 values become 0 points.
    """
    s = pd.to_numeric(series, errors="coerce").fillna(0)
    col_max = s.max()
    if col_max == 0:
        return pd.Series([0.0] * len(s), index=series.index)
    return (s / col_max) * max_points


def _stage_score_reseller(stage: str) -> float:
    """Points awarded based on how warm the conversation already is."""
    return {
        "warm":         20.0,
        "contacted":    15.0,
        "negotiating":  10.0,
        "new":           5.0,
        "closed_won":    0.0,
        "closed_lost":   0.0,
    }.get(stage, 5.0)


def _stage_score_store(stage: str) -> float:
    return {
        "warm":         30.0,
        "contacted":    20.0,
        "negotiating":  15.0,
        "new":          10.0,
        "closed_won":    0.0,
        "closed_lost":   0.0,
    }.get(stage, 10.0)


def _staleness_bonus(row, today: datetime) -> float:
    """
    Add 20 points if the lead has gone quiet for 14+ days AND is warm/contacted.
    These are the high-value fizzled conversations — re-engaging them is the
    highest-ROI action a BDR can take.
    """
    if row["stage"] not in ("warm", "contacted"):
        return 0.0
    ltd = row["last_touch_date"]
    if ltd is None or (isinstance(ltd, float) and pd.isna(ltd)):
        return 20.0  # No touch date at all — definitely stale
    try:
        delta = (today - pd.Timestamp(ltd)).days
        return 20.0 if delta >= 14 else 0.0
    except Exception:
        return 0.0


def score_resellers(df: pd.DataFrame, today: datetime = None) -> pd.DataFrame:
    """
    Score reseller leads and mark the top DM_SLOTS as dm_today = True.

    Returns the full dataframe (both resellers and stores) with new columns:
      priority_score  float 0-100 (resellers only; NaN for stores)
      dm_today        bool  True for the top 40 resellers
    """
    if today is None:
        today = datetime.now()

    resellers = df[
        (df["channel_type"] == "reseller") &
        (~df["stage"].isin(["closed_won", "closed_lost"]))
    ].copy()

    if resellers.empty:
        logger.warning("No scoreable reseller leads found")
        df["priority_score"] = np.nan
        df["dm_today"] = False
        return df

    resellers["_vel_pts"] = _normalise_col(resellers["sales_velocity_30d"], 30)
    resellers["_spend_pts"] = _normalise_col(resellers["est_monthly_spend_gbp"], 30)
    resellers["_stage_pts"] = resellers["stage"].apply(_stage_score_reseller)
    resellers["_stale_pts"] = resellers.apply(lambda r: _staleness_bonus(r, today), axis=1)

    resellers["priority_score"] = (
        resellers["_vel_pts"] +
        resellers["_spend_pts"] +
        resellers["_stage_pts"] +
        resellers["_stale_pts"]
    ).clip(0, 100).round(2)

    resellers = resellers.drop(columns=["_vel_pts", "_spend_pts", "_stage_pts", "_stale_pts"])
    resellers = resellers.sort_values("priority_score", ascending=False)

    # Top DM_SLOTS leads get DM'd today
    top_ids = set(resellers.head(DM_SLOTS)["lead_id"].tolist())

    # Merge scores back into full dataframe
    df = df.copy()
    score_map = resellers.set_index("lead_id")["priority_score"].to_dict()
    df["priority_score"] = df["lead_id"].map(score_map)
    df["dm_today"] = df["lead_id"].isin(top_ids)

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
    Add visit_priority (0-80) and city_cluster columns to store leads so
    field visits can be batched geographically.

    visit_priority = spend points (0-50) + stage points (0-30)
    city_cluster   = normalised city name (lowercased, stripped)
    """
    stores = df[df["channel_type"] == "store"].copy()

    if stores.empty:
        df["visit_priority"] = np.nan
        df["city_cluster"] = None
        return df

    stores["_spend_pts"] = _normalise_col(stores["est_monthly_spend_gbp"], 50)
    stores["_stage_pts"] = stores["stage"].apply(_stage_score_store)
    stores["visit_priority"] = (stores["_spend_pts"] + stores["_stage_pts"]).round(2)
    stores["city_cluster"] = (
        stores["city"]
        .fillna("unknown")
        .str.strip()
        .str.lower()
    )

    stores = stores.drop(columns=["_spend_pts", "_stage_pts"])

    visit_map = stores.set_index("lead_id")["visit_priority"].to_dict()
    city_map = stores.set_index("lead_id")["city_cluster"].to_dict()

    df = df.copy()
    df["visit_priority"] = df["lead_id"].map(visit_map)
    df["city_cluster"] = df["lead_id"].map(city_map)

    logger.info(
        "Scored %d store leads across %d cities",
        len(stores),
        stores["city_cluster"].nunique(),
    )

    return df
