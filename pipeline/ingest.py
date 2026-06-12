"""
ingest.py — Load and clean the raw pipeline Excel file.

This is the first thing that runs every morning. Its job is to take the
messy spreadsheet and turn it into a clean, consistent DataFrame that the
rest of the pipeline can trust. By the time data leaves this module every
value is the right type, every handle is lowercase with no @ symbols, and
duplicates have been removed.
"""

import re
import sys
import logging
import pandas as pd
from dateutil import parser as dateutil_parser
from datetime import datetime

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Stage normalisation map
# Each key is a raw value that might appear in the spreadsheet (lowercased +
# stripped). The value is the canonical stage name we use everywhere.
# ---------------------------------------------------------------------------
# Columns that must be present in the Excel file for the pipeline to run.
# If any are missing the pipeline will exit with a clear error rather than
# crashing mid-run with a cryptic KeyError or AttributeError.
REQUIRED_COLUMNS = [
    "lead_id",            # primary key used by state.py and every downstream module
    "handle",             # Instagram handle — deduplication key for resellers
    "stage",              # pipeline stage: new / contacted / warm / negotiating / closed_*
    "est_monthly_spend_gbp",  # spend estimate — biggest driver of reseller and store scores
    "sales_velocity_30d",     # sales throughput — velocity component of reseller score
    "first_seen_date",    # when the lead first appeared in the pipeline
    "last_touch_date",    # last outreach date — drives staleness bonus and re-engage flag
    "email",              # deduplication key for stores; used for dual-channel detection
    "phone",              # determines call vs email action for negotiating stores
    "num_touches",        # outreach count — used to pick the best row when deduplicating
]

STAGE_MAP = {
    "new":              "new",
    "new lead":         "new",
    "contacted":        "contacted",
    "contacted ":       "contacted",   # trailing space variant
    "call booked":      "contacted",
    "call-booked":      "contacted",
    "ghosted":          "contacted",   # touched but no reply — needs re-engage
    "no response":      "contacted",
    "reply":            "warm",
    "replied":          "warm",
    "warm":             "warm",
    "negotiating":      "negotiating",
    "in negotiation":   "negotiating",
    "won":              "closed_won",
    "closed won":       "closed_won",
    "lost":             "closed_lost",
    "closed lost":      "closed_lost",
}


def normalise_handle(raw) -> str | None:
    """Strip @, instagram.com/ prefix, lowercase, and whitespace."""
    if pd.isna(raw) or str(raw).strip() == "":
        return None
    s = str(raw).strip().lower()
    # Remove full URL prefix if present
    s = re.sub(r"https?://(www\.)?instagram\.com/", "", s)
    s = re.sub(r"instagram\.com/", "", s)
    # Remove leading @ symbol
    s = s.lstrip("@")
    return s.strip() or None


def normalise_stage(raw) -> str:
    """Map a raw stage string to one of the 6 canonical values."""
    if pd.isna(raw) or str(raw).strip() == "":
        return "new"
    key = str(raw).strip().lower()
    return STAGE_MAP.get(key, "new")


def parse_spend(raw) -> float:
    """Parse £1,234 or 1234 or blank → float. Returns 0.0 on failure."""
    if pd.isna(raw) or str(raw).strip() in ("", "-"):
        return 0.0
    cleaned = re.sub(r"[£,\s]", "", str(raw))
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def parse_date(raw) -> datetime | None:
    """
    Parse the many date formats in the spreadsheet.

    Rules:
    - ISO (2026-01-04), DD/MM/YYYY (04/01/2026) → parse directly
    - Short month names without year (Jan 9, Dec 31, Feb 20):
        assume year = 2025 if month is December, else 2026
    - Returns None if unparseable
    """
    if pd.isna(raw):
        return None

    # Already a datetime / date (pandas can yield these)
    if isinstance(raw, (datetime, pd.Timestamp)):
        return pd.Timestamp(raw).to_pydatetime()

    s = str(raw).strip()
    if not s:
        return None

    # Check if this looks like a short "Mon DD" with no year (e.g. "Jan 9")
    short_month = re.match(
        r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}$",
        s, re.IGNORECASE
    )
    if short_month:
        month_str = short_month.group(1).capitalize()
        year = 2025 if month_str == "Dec" else 2026
        s = f"{s} {year}"

    try:
        # dayfirst=True handles DD/MM/YYYY correctly
        return dateutil_parser.parse(s, dayfirst=True)
    except (ValueError, OverflowError):
        return None


def normalise_phone(raw) -> str | None:
    """Strip spaces; convert 0044 prefix to +44."""
    if pd.isna(raw) or str(raw).strip() == "":
        return None
    s = re.sub(r"\s+", "", str(raw))
    if s.startswith("0044"):
        s = "+44" + s[4:]
    return s


def validate_email(raw) -> bool:
    """Return False if the email is clearly malformed."""
    if pd.isna(raw) or str(raw).strip() == "":
        return False   # blank is not valid for our purposes
    s = str(raw).strip()
    # Two @ signs or no dot after the @
    if s.count("@") != 1:
        return False
    local, domain = s.split("@", 1)
    if "." not in domain:
        return False
    return True


def _resolve_date_for_dedup(ts):
    """Return a sortable value — NaT/None becomes a very old date."""
    if ts is None or (isinstance(ts, float) and pd.isna(ts)):
        return datetime(2000, 1, 1)
    if isinstance(ts, pd.Timestamp):
        return ts.to_pydatetime()
    return ts


def load_pipeline(xlsx_path: str, include_day2: bool = False) -> pd.DataFrame:
    """
    Load, merge (optionally), and clean the pipeline spreadsheet.

    Parameters
    ----------
    xlsx_path : str
        Path to the Excel file.
    include_day2 : bool
        When True, also load the new_drop_day2 tab and append it before
        cleaning, so new leads flow through the same pipeline.

    Returns
    -------
    pd.DataFrame  Clean, typed DataFrame ready for classify.py
    """
    logger.info("Reading pipeline tab from %s", xlsx_path)
    df_main = pd.read_excel(xlsx_path, sheet_name="pipeline")

    if include_day2:
        logger.info("Also reading new_drop_day2 tab")
        df_day2 = pd.read_excel(xlsx_path, sheet_name="new_drop_day2")
        df_main["source_tab"] = "pipeline"
        df_day2["source_tab"] = "new_drop_day2"
        df = pd.concat([df_main, df_day2], ignore_index=True)
        logger.info("Combined %d main + %d day2 = %d total rows",
                    len(df_main), len(df_day2), len(df))
    else:
        df = df_main.copy()
        df["source_tab"] = "pipeline"
        logger.info("Loaded %d rows from pipeline tab", len(df))

    raw_count = len(df)

    # --- Column validation ---
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        print(
            "\n❌  Pipeline aborted — the following required columns are missing "
            f"from the Excel file:\n\n"
            + "".join(f"    • {col}\n" for col in missing)
            + "\nCheck that the spreadsheet matches the expected format and re-run.\n"
        )
        sys.exit(1)

    # --- Handle normalisation ---
    df["handle"] = df["handle"].apply(normalise_handle)

    # --- Stage normalisation ---
    df["stage"] = df["stage"].apply(normalise_stage)

    # --- Spend parsing ---
    df["est_monthly_spend_gbp"] = df["est_monthly_spend_gbp"].apply(parse_spend)

    # --- Date parsing ---
    df["first_seen_date"] = df["first_seen_date"].apply(parse_date)
    df["last_touch_date"] = df["last_touch_date"].apply(parse_date)

    # --- Phone normalisation ---
    df["phone"] = df["phone"].apply(normalise_phone)

    # --- Email validation flag ---
    df["email_valid"] = df["email"].apply(validate_email)

    # --- num_touches: ensure numeric ---
    df["num_touches"] = pd.to_numeric(df["num_touches"], errors="coerce").fillna(0).astype(int)

    # --- Deduplication ---
    # Sort so that the "best" row per duplicate group comes first:
    # most recent last_touch_date, then highest num_touches.
    df["_sort_date"] = df["last_touch_date"].apply(_resolve_date_for_dedup)
    df = df.sort_values(
        ["_sort_date", "num_touches"],
        ascending=[False, False]
    )

    # Deduplicate by handle (for resellers who have an Instagram handle)
    before = len(df)
    df = df.drop_duplicates(subset=["handle"], keep="first")
    handle_dupes = before - len(df)

    # Deduplicate by email (for stores — only where email is actually present)
    before = len(df)
    email_mask = df["email"].notna() & (df["email"].str.strip() != "")
    df_with_email = df[email_mask].drop_duplicates(subset=["email"], keep="first")
    df_no_email = df[~email_mask]
    df = pd.concat([df_with_email, df_no_email], ignore_index=True)
    email_dupes = before - len(df)

    total_dupes = handle_dupes + email_dupes
    logger.info(
        "Removed %d duplicates (%d by handle, %d by email). %d clean rows remain.",
        total_dupes, handle_dupes, email_dupes, len(df)
    )

    df = df.drop(columns=["_sort_date"]).reset_index(drop=True)

    # Expose duplicate count as a module-level attribute so run.py can report it
    df.attrs["duplicates_removed"] = total_dupes
    df.attrs["raw_count"] = raw_count

    return df
