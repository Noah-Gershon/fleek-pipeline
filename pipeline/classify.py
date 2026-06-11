"""
classify.py — Classify each lead as 'reseller' or 'store'.

This matters because the two types are completely different sales motions:
- Resellers (Instagram sellers, Depop, Vinted, Whatnot) get Instagram DMs.
- Stores (physical shops) get emails, calls, and in-person visits.

We classify by looking at the actual data in each row, not just the source label,
because the source label is often inconsistent or wrong.
"""

import logging
import pandas as pd

logger = logging.getLogger(__name__)

# Source values that indicate a reseller platform
RESELLER_SOURCES = {"instagram", "depop", "ebay", "vinted", "whatnot", "ig"}

# Source values that indicate a physical store
STORE_SOURCES = {"store", "physical", "google_maps", "in-person", "in_person"}


def classify_leads(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add 'channel_type' (reseller | store) and 'has_instagram' (bool) columns.

    Classification priority:
    1. If city is present AND (email OR phone is present) → store
       (physical shops have a location and a contact method)
    2. If followers > 0 OR active_listings > 0 → reseller
       (these are Instagram/marketplace metrics, only resellers have them)
    3. If both signals present → store, but flag has_instagram = True
       so we know a DM is also an option
    4. Fall back to the source column if neither signal is clear
    5. Default to reseller if genuinely ambiguous
    """
    channel_types = []
    has_instagrams = []

    for _, row in df.iterrows():
        has_location = (
            pd.notna(row.get("city")) and str(row.get("city", "")).strip() != ""
        )
        has_contact = (
            (pd.notna(row.get("email")) and str(row.get("email", "")).strip() != "")
            or
            (pd.notna(row.get("phone")) and str(row.get("phone", "")).strip() != "")
        )
        has_social = (
            (pd.notna(row.get("followers")) and float(row.get("followers", 0) or 0) > 0)
            or
            (pd.notna(row.get("active_listings")) and float(row.get("active_listings", 0) or 0) > 0)
        )
        has_handle = (
            pd.notna(row.get("handle")) and str(row.get("handle", "")).strip() != ""
        )

        store_signal = has_location and has_contact
        reseller_signal = has_social

        if store_signal and reseller_signal:
            # Has both — classify as store but note DM is also possible
            channel_types.append("store")
            has_instagrams.append(has_handle)
        elif store_signal:
            channel_types.append("store")
            has_instagrams.append(has_handle)
        elif reseller_signal:
            channel_types.append("reseller")
            has_instagrams.append(True)
        else:
            # Fall back to source column
            source_raw = str(row.get("source", "")).strip().lower().replace(" ", "_")
            if any(s in source_raw for s in STORE_SOURCES):
                channel_types.append("store")
                has_instagrams.append(has_handle)
            elif any(s in source_raw for s in RESELLER_SOURCES):
                channel_types.append("reseller")
                has_instagrams.append(has_handle or False)
            else:
                # Genuinely ambiguous — default to reseller
                channel_types.append("reseller")
                has_instagrams.append(has_handle or False)

    df = df.copy()
    df["channel_type"] = channel_types
    df["has_instagram"] = has_instagrams

    # Dual-channel: reseller with both a valid handle AND a valid email.
    # These leads can receive a DM and a separate email sequence without
    # competing for the same 40-slot DM cap.
    has_handle_col = df["handle"].notna() & (df["handle"].str.strip() != "")
    has_valid_email = df.get("email_valid", pd.Series(False, index=df.index))
    df["dual_channel"] = (
        (df["channel_type"] == "reseller") & has_handle_col & has_valid_email
    )

    reseller_count = (df["channel_type"] == "reseller").sum()
    store_count = (df["channel_type"] == "store").sum()
    dual_count = df["dual_channel"].sum()
    logger.info(
        "Classified %d resellers and %d stores (%d stores also have Instagram). "
        "%d dual-channel resellers (handle + valid email).",
        reseller_count, store_count,
        df[(df["channel_type"] == "store") & df["has_instagram"]].shape[0],
        dual_count,
    )

    return df
