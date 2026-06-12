"""
dashboard.py — Build a single-file HTML dashboard from the processed DataFrame.

Called by run.py after all other modules have run. Produces a self-contained
HTML file with no external dependencies — open it in any browser, works on mobile.
"""

import html
import pandas as pd
from datetime import datetime
from pathlib import Path

STAGE_ORDER = ["new", "contacted", "warm", "negotiating", "closed_won", "closed_lost"]

STAGE_BADGE = {
    "new":          ("#e5e7eb", "#4b5563"),
    "contacted":    ("#dbeafe", "#1d4ed8"),
    "warm":         ("#fef3c7", "#b45309"),
    "negotiating":  ("#ede9fe", "#6d28d9"),
    "closed_won":   ("#d1fae5", "#065f46"),
    "closed_lost":  ("#fee2e2", "#991b1b"),
}

STAGE_BAR = {
    "new":          "#9ca3af",
    "contacted":    "#60a5fa",
    "warm":         "#fbbf24",
    "negotiating":  "#a78bfa",
    "closed_won":   "#34d399",
    "closed_lost":  "#f87171",
}

CHANNEL_ICON = {"dm": "💬", "email": "✉️", "call": "📞"}


# ── Formatting helpers ────────────────────────────────────────────────────────

def _fmt_date(today_str: str) -> str:
    try:
        return datetime.strptime(today_str, "%Y-%m-%d").strftime("%A %d %B %Y")
    except Exception:
        return today_str


def _fmt_gbp(value: float) -> str:
    if value >= 1_000_000:
        return f"£{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"£{value:,.0f}"
    return f"£{value:.0f}"


def _stage_badge(stage: str) -> str:
    bg, fg = STAGE_BADGE.get(stage, ("#eee", "#333"))
    return (
        f'<span class="badge" style="background:{bg};color:{fg}">'
        f'{html.escape(stage)}</span>'
    )


def _get_score(row: pd.Series):
    for col in ("priority_score", "visit_priority"):
        v = row.get(col)
        if v is not None:
            try:
                f = float(v)
                if f == f:
                    return f
            except (TypeError, ValueError):
                pass
    return None


def _days_since(ltd, today_dt: datetime):
    if ltd is None or (isinstance(ltd, float) and ltd != ltd):
        return None
    try:
        return int((today_dt - pd.Timestamp(ltd)).days)
    except Exception:
        return None


# ── Funnel bars ───────────────────────────────────────────────────────────────

def _funnel_html(stage_counts: dict, total: int) -> str:
    max_count = max((stage_counts.get(s, 0) for s in STAGE_ORDER), default=1) or 1
    rows = []
    for stage in STAGE_ORDER:
        count = stage_counts.get(stage, 0)
        if not count:
            continue
        bar_pct = int(count / max_count * 100)
        bar_colour = STAGE_BAR.get(stage, "#ccc")
        bg, fg = STAGE_BADGE.get(stage, ("#eee", "#333"))
        pct_label = f"{count / total * 100:.0f}%" if total else "0%"
        rows.append(
            f'<div class="funnel-row">'
            f'<span class="badge funnel-badge" style="background:{bg};color:{fg}">'
            f'{html.escape(stage)}</span>'
            f'<div class="funnel-track">'
            f'<div class="funnel-fill" style="width:{bar_pct}%;background:{bar_colour}"></div>'
            f'</div>'
            f'<span class="funnel-count"><strong>{count}</strong>'
            f' <span class="funnel-pct">{pct_label}</span></span>'
            f'</div>'
        )
    return "\n".join(rows)


# ── Re-engage panel ───────────────────────────────────────────────────────────

def _reengage_card(row: pd.Series, days: int | None) -> str:
    handle = str(row.get("handle") or "")
    store_name = str(row.get("store_name") or "")
    lead_id = str(row.get("lead_id") or "")
    name = html.escape(handle or store_name or lead_id)
    stage = str(row.get("stage", ""))
    score = _get_score(row)
    score_str = f"{score:.1f}" if score is not None else "—"
    days_str = f"{days} days silent" if days is not None else "no contact date"
    reason = html.escape(str(row.get("score_reason") or ""))
    return (
        f'<div class="re-card">'
        f'  <div class="re-card-top"><span class="re-name">{name}</span>{_stage_badge(stage)}</div>'
        f'  <div class="re-days">&#x23F0; {days_str}</div>'
        f'  <div class="re-meta">Score: {score_str}</div>'
        f'  {f"<div class=re-reason>{reason}</div>" if reason else ""}'
        f'</div>'
    )


def _reengage_section(df: pd.DataFrame, today_dt: datetime) -> str:
    if "reengage_today" not in df.columns:
        return ""
    re_df = df[df["reengage_today"] == True].copy()
    if re_df.empty:
        return ""
    sort_col = "priority_score" if "priority_score" in re_df.columns else "visit_priority"
    re_df = re_df.sort_values(sort_col, ascending=False, na_position="last")
    count = len(re_df)
    re_value = float(re_df["est_monthly_spend_gbp"].fillna(0).sum()) * 12 if "est_monthly_spend_gbp" in re_df.columns else 0.0
    re_value_str = _fmt_gbp(re_value)
    cards = "\n".join(
        _reengage_card(row, _days_since(row.get("last_touch_date"), today_dt))
        for _, row in re_df.iterrows()
    )
    return f"""<div class="reengage-panel" id="reengage-panel">
  <div class="reengage-header" onclick="toggleReengage()">
    <span>&#x1F525; <strong>{count} warm lead{"s" if count != 1 else ""} gone quiet</strong> — re-engage today &nbsp;<span class="re-value">{re_value_str} est. value at risk</span></span>
    <span class="reengage-toggle" id="reengage-toggle">&#9660; Hide</span>
  </div>
  <div class="reengage-body" id="reengage-body">
    <div class="re-grid">{cards}</div>
  </div>
</div>"""


# ── Dual-channel panel ────────────────────────────────────────────────────────

def _dual_card(row: pd.Series) -> str:
    handle = str(row.get("handle") or "")
    email = str(row.get("email") or "")
    lead_id = str(row.get("lead_id") or "")
    name = html.escape(handle or lead_id)
    stage = str(row.get("stage", ""))
    score = _get_score(row)
    score_str = f"{score:.1f}" if score is not None else "—"
    reason = html.escape(str(row.get("score_reason") or "")[:90])
    return (
        f'<div class="dc-card">'
        f'  <div class="dc-card-top"><span class="dc-name">{name}</span>{_stage_badge(stage)}</div>'
        f'  <div class="dc-email">&#9993; {html.escape(email)}</div>'
        f'  <div class="dc-score">Score: {score_str}</div>'
        f'  {f"<div class=dc-reason>{reason}</div>" if reason else ""}'
        f'</div>'
    )


def _dual_channel_section(df: pd.DataFrame) -> str:
    if "dual_channel" not in df.columns:
        return ""
    dc_df = df[df["dual_channel"] == True].copy()
    if dc_df.empty:
        return ""
    if "priority_score" in dc_df.columns:
        dc_df = dc_df.sort_values("priority_score", ascending=False, na_position="last")
    count = len(dc_df)
    cards = "\n".join(_dual_card(r) for _, r in dc_df.iterrows())
    return f"""<div class="dual-panel" id="dual-panel">
  <div class="dual-header" onclick="toggleDual()">
    <span>&#x1F517; <strong>{count} dual-channel lead{"s" if count != 1 else ""}</strong> — DM + email sequence, no extra DM slots used</span>
    <span class="dual-toggle" id="dual-toggle">&#9654; Show</span>
  </div>
  <div class="dual-body" id="dual-body" style="display:none">
    <p class="dual-note">These resellers have both an Instagram handle and a valid email address. You can send a DM today (counts against the 40-cap as normal) and run them through a separate email sequence at no extra cost to the DM budget.</p>
    <div class="dc-grid">{cards}</div>
  </div>
</div>"""


# ── Visit planner ─────────────────────────────────────────────────────────────

def _visit_planner_html(store_df: pd.DataFrame) -> str:
    if store_df.empty:
        return "<p class='empty'>No active store leads to plan visits for.</p>"

    # Only plan visits for stores with a known city
    plannable = store_df[
        store_df["city_cluster"].notna() &
        (~store_df["city_cluster"].isin(["unknown", "", "nan"]))
    ].copy()

    if plannable.empty:
        return "<p class='empty'>No store leads with known cities.</p>"

    val_col = "pipeline_value_gbp" if "pipeline_value_gbp" in plannable.columns else None
    if val_col is None:
        plannable["_val"] = plannable["est_monthly_spend_gbp"] * 12
        val_col = "_val"

    # Sort cities by total annual value descending — highest-value days first
    city_totals = (
        plannable.groupby("city_cluster")[val_col]
        .sum()
        .sort_values(ascending=False)
    )

    groups = []
    for city_key, total_val in city_totals.items():
        city_stores = plannable[plannable["city_cluster"] == city_key].copy()
        if "visit_priority" in city_stores.columns:
            city_stores = city_stores.sort_values(
                "visit_priority", ascending=False, na_position="last"
            )

        city_name = city_key.title()
        n = len(city_stores)
        val_str = _fmt_gbp(total_val)
        safe_id = html.escape(city_key.replace(" ", "-"))

        cards = "\n".join(_lead_card(r) for _, r in city_stores.iterrows())

        groups.append(
            f'<div class="city-group">'
            f'<div class="city-header" onclick="toggleCity(\'{safe_id}\')">'
            f'  <div class="city-info">'
            f'    <span class="city-pin">&#x1F4CD;</span>'
            f'    <span class="city-name">{html.escape(city_name)}</span>'
            f'    <span class="city-sep">&mdash;</span>'
            f'    <span class="city-meta">'
            f'      {n} store{"s" if n != 1 else ""}'
            f'      &mdash; {val_str} est. annual value'
            f'    </span>'
            f'  </div>'
            f'  <span class="city-chevron" id="chev-{safe_id}">&#9660; Hide</span>'
            f'</div>'
            f'<div class="city-body" id="city-{safe_id}">'
            f'  <div class="cards">{cards}</div>'
            f'</div>'
            f'</div>'
        )

    total_cities = len(city_totals)
    total_stores = len(plannable)
    grand_total = _fmt_gbp(float(city_totals.sum()))

    summary = (
        f'<div class="visit-summary">'
        f'&#x1F4CB; {total_cities} cit{"ies" if total_cities != 1 else "y"}'
        f' &middot; {total_stores} store{"s" if total_stores != 1 else ""}'
        f' &middot; {grand_total} total annual value'
        f'</div>'
    )

    return summary + "\n".join(groups)


# ── Lead cards ────────────────────────────────────────────────────────────────

def _lead_card(row: pd.Series, show_sent_btn: bool = False,
               show_last_contact: bool = False, today_dt: datetime | None = None) -> str:
    handle = str(row.get("handle") or "")
    store_name = str(row.get("store_name") or "")
    lead_id = str(row.get("lead_id") or "")
    name = html.escape(handle or store_name or lead_id)

    stage = str(row.get("stage", ""))
    channel = str(row.get("message_channel") or "")
    draft = html.escape(str(row.get("message_draft") or ""))
    action = html.escape(str(row.get("next_action") or ""))
    reason = html.escape(str(row.get("score_reason") or ""))

    score = _get_score(row)
    score_str = f"{score:.1f}" if score is not None else "—"

    city_raw = str(row.get("city_cluster") or row.get("city") or "")
    city = city_raw if city_raw not in ("", "nan") else ""

    is_day2   = str(row.get("source_tab", "")) == "new_drop_day2"
    already   = bool(row.get("already_handled", False))
    is_dual   = bool(row.get("dual_channel", False))
    channel_icon = CHANNEL_ICON.get(channel, "")

    new_pill     = '<span class="pill-new">NEW</span>' if is_day2 else ""
    handled_pill = '<span class="pill-handled">handled</span>' if already else ""
    dual_pill    = '<span class="pill-dual">&#x1F517; DM+email</span>' if is_dual else ""
    city_pill    = f'<span class="pill-meta">&#x1F4CD; {html.escape(city.title())}</span>' if city else ""
    channel_pill = (
        f'<span class="pill-channel">{channel_icon} {html.escape(channel)}</span>'
        if channel and channel != "none" else ""
    )
    score_reason_html = f'<div class="score-reason">{reason}</div>' if reason else ""

    last_contact_html = ""
    if show_last_contact:
        days = _days_since(row.get("last_touch_date"), today_dt or datetime.today())
        if days is not None:
            last_contact_html = f'<div class="re-days">&#x23F0; {days} day{"s" if days != 1 else ""} since last contact</div>\n'
        else:
            last_contact_html = '<div class="re-days never-contacted">Never contacted</div>\n'

    sent_btn_html = (
        f'  <div class="sent-row">'
        f'<button class="sent-btn" onclick="markSent(this,\'{html.escape(lead_id)}\')">Mark sent</button>'
        f'</div>\n'
        if show_sent_btn else ""
    )

    return (
        f'<div class="card" data-city="{html.escape(str(row.get("city_cluster") or ""))}"'
        f' data-lead-id="{html.escape(lead_id)}">\n'
        f'  <div class="card-head">\n'
        f'    <div class="card-name-row">\n'
        f'      <span class="lead-name">{name}</span>\n'
        f'      {new_pill}{handled_pill}{dual_pill}\n'
        f'    </div>\n'
        f'    <div class="card-badges">\n'
        f'      {_stage_badge(stage)}\n'
        f'      <span class="score-label">Score: {score_str}</span>\n'
        f'    </div>\n'
        f'  </div>\n'
        f'  {score_reason_html}\n'
        f'  {last_contact_html}'
        f'  <div class="card-pills">\n'
        f'    {city_pill}{channel_pill}'
        f'    <span class="pill-action">&#9889; {action}</span>\n'
        f'  </div>\n'
        f'  <div class="draft-box">\n'
        f'    <button class="copy-btn" onclick="copyDraft(this)">Copy</button>\n'
        f'    <pre class="draft-text">{draft}</pre>\n'
        f'  </div>\n'
        f'{sent_btn_html}'
        f'</div>'
    )


# ── Main builder ──────────────────────────────────────────────────────────────

def build_dashboard(
    df: pd.DataFrame,
    out_path: Path,
    today_str: str,
    pipeline_value_total: float = 0,
) -> None:
    today_dt = datetime.strptime(today_str, "%Y-%m-%d")
    pretty_date = _fmt_date(today_str)
    pipeline_value_str = _fmt_gbp(pipeline_value_total)

    total       = len(df)
    resellers   = int((df["channel_type"] == "reseller").sum()) if "channel_type" in df.columns else 0
    stores_n    = int((df["channel_type"] == "store").sum()) if "channel_type" in df.columns else 0
    dms_today   = int((df["dm_today"] == True).sum()) if "dm_today" in df.columns else 0
    email_count = int((df["message_channel"] == "email").sum()) if "message_channel" in df.columns else 0
    call_count  = int((df["message_channel"] == "call").sum()) if "message_channel" in df.columns else 0
    day2_count  = int(
        (df.get("source_tab", pd.Series("", index=df.index)) == "new_drop_day2").sum()
    )
    reengage_count = int(df["reengage_today"].sum()) if "reengage_today" in df.columns else 0
    dual_count     = int(df["dual_channel"].sum()) if "dual_channel" in df.columns else 0

    stage_counts   = df["stage"].value_counts().to_dict() if "stage" in df.columns else {}
    funnel         = _funnel_html(stage_counts, total)
    reengage_html  = _reengage_section(df, today_dt)
    dual_html      = _dual_channel_section(df)

    # ── DMs tab ───────────────────────────────────────────────────────────────
    dm_df = (
        df[df["dm_today"] == True].copy()
        if "dm_today" in df.columns else pd.DataFrame()
    )
    if not dm_df.empty and "priority_score" in dm_df.columns:
        dm_df = dm_df.sort_values("priority_score", ascending=False)
    dm_cards = (
        "\n".join(_lead_card(r, show_sent_btn=True) for _, r in dm_df.iterrows())
        if not dm_df.empty else "<p class='empty'>No DMs queued today.</p>"
    )

    # ── Store outreach tab ────────────────────────────────────────────────────
    store_df = pd.DataFrame()
    if "channel_type" in df.columns:
        store_df = df[
            (df["channel_type"] == "store") &
            (~df["stage"].isin(["closed_won", "closed_lost"]))
        ].copy()
        if not store_df.empty and "visit_priority" in store_df.columns:
            store_df = store_df.sort_values("visit_priority", ascending=False, na_position="last")

    cities = sorted(
        {str(r.get("city_cluster") or "") for _, r in store_df.iterrows()}
        - {"", "nan", "unknown"}
    )
    city_btns = "".join(
        f'<button class="city-btn" onclick="filterCity(this,\'{html.escape(c)}\')">'
        f'{html.escape(c.title())}</button>'
        for c in cities
    )
    store_cards = (
        "\n".join(_lead_card(r, show_last_contact=True, today_dt=today_dt) for _, r in store_df.iterrows())
        if not store_df.empty else "<p class='empty'>No store outreach queued.</p>"
    )

    # ── Visit Planner tab ────────────────────────────────────────────────────
    visit_html = _visit_planner_html(store_df)

    # Sidebar optional stats
    day2_stat = (
        f'<div class="stat day2-stat"><span>New today (day 2)</span>'
        f'<strong>{day2_count}</strong></div>'
        if day2_count > 0 else ""
    )
    reengage_stat = (
        f'<div class="stat re-stat"><span>Re-engage today</span>'
        f'<strong>{reengage_count}</strong></div>'
        if reengage_count > 0 else ""
    )
    dual_stat = (
        f'<div class="stat dc-stat"><span>Dual-channel</span>'
        f'<strong>{dual_count}</strong></div>'
        if dual_count > 0 else ""
    )

    # Visit planner city/store totals for tab label
    plannable_stores = (
        store_df[
            store_df["city_cluster"].notna() &
            (~store_df["city_cluster"].isin(["unknown", "", "nan"]))
        ] if not store_df.empty else pd.DataFrame()
    )
    visit_city_count = plannable_stores["city_cluster"].nunique() if not plannable_stores.empty else 0
    visit_store_count = len(plannable_stores)

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fleek Pipeline &mdash; {today_str}</title>
<style>
*, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}

body {{
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  background: #f0f2f5; color: #1a1d23;
  min-height: 100vh; display: flex; flex-direction: column;
}}

/* ── Banner ──────────────────────────────────────────────────────── */
.banner {{
  background: #1a1d23; border-bottom: 2.5px solid #f59e0b;
  padding: 11px 32px; display: flex; justify-content: space-between;
  align-items: center; flex-shrink: 0; gap: 12px;
}}
.banner-title {{
  font-size: 0.97rem; font-weight: 700; color: #fff;
  letter-spacing: 0.02em; white-space: nowrap;
}}
.banner-right {{ display: flex; align-items: center; gap: 20px; flex-shrink: 0; }}
.banner-value {{ font-size: 0.83rem; color: #34d399; font-weight: 600; white-space: nowrap; }}
.banner-value-label {{ font-size: 0.72rem; color: #6b7280; font-weight: 400; margin-left: 3px; }}
.banner-date {{ font-size: 0.8rem; color: #6b7280; white-space: nowrap; }}

/* ── Layout ──────────────────────────────────────────────────────── */
.layout {{ display: flex; flex: 1; min-height: 0; }}

nav {{
  width: 210px; flex-shrink: 0; background: #1a1d23;
  padding: 22px 14px 24px; display: flex; flex-direction: column;
}}
.nav-label {{
  font-size: 0.66rem; text-transform: uppercase;
  letter-spacing: 0.12em; color: #4b5563; margin: 20px 0 8px;
}}
.nav-label:first-child {{ margin-top: 0; }}
.stat {{
  font-size: 0.83rem; color: #9ca3af;
  display: flex; justify-content: space-between; align-items: center;
  margin-bottom: 5px; padding: 0 2px;
}}
.stat strong {{ color: #f3f4f6; font-weight: 600; }}
.day2-stat span, .day2-stat strong {{ color: #34d399; }}
.re-stat span, .re-stat strong {{ color: #fb923c; }}
.dc-stat span, .dc-stat strong {{ color: #2dd4bf; }}
.tab-btn {{
  display: block; width: 100%; text-align: left; background: none;
  border: none; color: #9ca3af; padding: 8px 10px; border-radius: 6px;
  cursor: pointer; font-size: 0.86rem;
  transition: background 0.12s, color 0.12s; margin-top: 4px;
}}
.tab-btn.active, .tab-btn:hover {{ background: #2a2e38; color: #fff; }}

main {{ flex: 1; padding: 26px 30px; overflow-y: auto; min-width: 0; }}

/* ── Funnel ──────────────────────────────────────────────────────── */
.funnel-card {{
  background: #fff; border-radius: 12px; padding: 20px 24px 16px;
  margin-bottom: 20px; box-shadow: 0 1px 4px rgba(0,0,0,.07);
  border: 1px solid #f3f4f6;
}}
.funnel-card h3 {{
  font-size: 0.72rem; text-transform: uppercase;
  letter-spacing: 0.1em; color: #9ca3af; margin-bottom: 16px;
}}
.funnel-row {{ display: flex; align-items: center; gap: 12px; margin-bottom: 9px; }}
.funnel-badge {{ min-width: 96px; text-align: center; }}
.funnel-track {{ flex: 1; height: 20px; background: #f3f4f6; border-radius: 4px; overflow: hidden; }}
.funnel-fill {{ height: 100%; border-radius: 4px; transition: width 0.5s ease; }}
.funnel-count {{ font-size: 0.82rem; color: #374151; white-space: nowrap; min-width: 64px; text-align: right; }}
.funnel-pct {{ color: #9ca3af; }}

/* ── Re-engage panel ─────────────────────────────────────────────── */
.reengage-panel {{
  background: #fffbeb; border: 1.5px solid #fcd34d;
  border-radius: 12px; margin-bottom: 20px; overflow: hidden;
}}
.reengage-header {{
  display: flex; justify-content: space-between; align-items: center;
  padding: 13px 20px; cursor: pointer; user-select: none;
  font-size: 0.9rem; color: #92400e;
  background: #fef3c7; border-bottom: 1px solid #fde68a;
}}
.reengage-header:hover {{ background: #fde68a; }}
.reengage-toggle {{ font-size: 0.78rem; color: #b45309; font-weight: 600; }}
.re-value {{ font-size: 0.78rem; color: #b45309; font-weight: 600; opacity: 0.85; }}
.reengage-body {{ padding: 16px 18px; }}
.re-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(240px,1fr)); gap: 10px; }}
.re-card {{ background: #fff; border: 1px solid #fde68a; border-radius: 8px; padding: 12px 14px; }}
.re-card-top {{ display: flex; align-items: center; gap: 7px; margin-bottom: 6px; flex-wrap: wrap; }}
.re-name {{ font-weight: 700; font-size: 0.88rem; }}
.re-days {{ font-size: 0.8rem; font-weight: 600; color: #b45309; margin-bottom: 3px; }}
.re-days.never-contacted {{ color: #d97706; font-weight: 500; }}
.re-meta {{ font-size: 0.76rem; color: #9ca3af; margin-bottom: 3px; }}
.re-reason {{ font-size: 0.75rem; color: #6b7280; line-height: 1.4; margin-top: 4px; }}

/* ── Dual-channel panel ──────────────────────────────────────────── */
.dual-panel {{
  background: #f0fdfa; border: 1.5px solid #5eead4;
  border-radius: 12px; margin-bottom: 20px; overflow: hidden;
}}
.dual-header {{
  display: flex; justify-content: space-between; align-items: center;
  padding: 13px 20px; cursor: pointer; user-select: none;
  font-size: 0.9rem; color: #0d9488;
  background: #ccfbf1; border-bottom: 1px solid #99f6e4;
}}
.dual-header:hover {{ background: #99f6e4; }}
.dual-toggle {{ font-size: 0.78rem; color: #0d9488; font-weight: 600; }}
.dual-body {{ padding: 16px 18px; }}
.dual-note {{ font-size: 0.82rem; color: #6b7280; margin-bottom: 14px; line-height: 1.5; }}
.dc-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(240px,1fr)); gap: 10px; }}
.dc-card {{ background: #fff; border: 1px solid #99f6e4; border-radius: 8px; padding: 12px 14px; }}
.dc-card-top {{ display: flex; align-items: center; gap: 7px; margin-bottom: 6px; flex-wrap: wrap; }}
.dc-name {{ font-weight: 700; font-size: 0.88rem; }}
.dc-email {{ font-size: 0.78rem; color: #0d9488; margin-bottom: 3px; }}
.dc-score {{ font-size: 0.76rem; color: #9ca3af; margin-bottom: 3px; }}
.dc-reason {{ font-size: 0.75rem; color: #6b7280; line-height: 1.4; margin-top: 4px; }}

/* ── Visit Planner ───────────────────────────────────────────────── */
.visit-summary {{
  background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px;
  padding: 10px 16px; font-size: 0.83rem; color: #1d4ed8; margin-bottom: 22px;
}}
.city-group {{ margin-bottom: 28px; }}
.city-header {{
  display: flex; justify-content: space-between; align-items: center;
  background: #fff; border: 1px solid #e5e7eb;
  border-left: 4px solid #3b82f6; border-radius: 10px;
  padding: 14px 18px; cursor: pointer; user-select: none;
  margin-bottom: 14px; transition: background 0.12s;
}}
.city-header:hover {{ background: #f8fafc; }}
.city-info {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
.city-pin {{ font-size: 1rem; }}
.city-name {{ font-weight: 700; font-size: 1.05rem; color: #1a1d23; }}
.city-sep {{ color: #9ca3af; }}
.city-meta {{ font-size: 0.83rem; color: #6b7280; }}
.city-chevron {{ font-size: 0.78rem; color: #3b82f6; font-weight: 600; flex-shrink: 0; }}
.city-body {{ margin-bottom: 8px; }}

/* ── Tabs ────────────────────────────────────────────────────────── */
.tab-content {{ display: none; }}
.tab-content.active {{ display: block; }}
.tab-header {{ display: flex; align-items: baseline; gap: 10px; margin-bottom: 18px; }}
.tab-header h2 {{ font-size: 1.05rem; font-weight: 700; }}
.tab-sub {{ font-size: 0.82rem; color: #9ca3af; }}

/* ── Cards ───────────────────────────────────────────────────────── */
.cards {{
  display: grid; grid-template-columns: repeat(auto-fill, minmax(360px,1fr)); gap: 16px;
}}
.card {{
  background: #fff; border-radius: 12px; padding: 17px 18px;
  box-shadow: 0 1px 4px rgba(0,0,0,.07); border: 1px solid #f3f4f6;
  transition: box-shadow 0.15s, transform 0.15s;
}}
.card:hover {{ box-shadow: 0 4px 18px rgba(0,0,0,.1); transform: translateY(-1px); }}
.card.hidden {{ display: none; }}
.card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 6px; }}
.card-name-row {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }}
.lead-name {{ font-weight: 700; font-size: 0.95rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 160px; }}
.card-badges {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
.score-reason {{
  font-size: 0.77rem; color: #6b7280; margin-bottom: 9px; line-height: 1.4;
  padding: 5px 8px; background: #fafafa; border-radius: 5px; border-left: 2px solid #e5e7eb;
}}

/* ── Pills ───────────────────────────────────────────────────────── */
.badge {{
  padding: 2px 9px; border-radius: 12px; font-size: 0.73rem;
  font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; white-space: nowrap;
}}
.pill-new {{
  background: #d1fae5; color: #065f46; border: 1px solid #6ee7b7;
  padding: 2px 7px; border-radius: 10px; font-size: 0.67rem;
  font-weight: 800; text-transform: uppercase; letter-spacing: 0.07em;
}}
.pill-handled {{ font-size: 0.71rem; color: #9ca3af; font-style: italic; }}
.pill-dual {{
  background: #ede9fe; color: #6d28d9; padding: 2px 8px;
  border-radius: 10px; font-size: 0.71rem; font-weight: 700;
}}
.score-label {{ font-size: 0.73rem; color: #9ca3af; white-space: nowrap; }}
.card-pills {{ display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 12px; }}
.pill-meta {{ font-size: 0.76rem; background: #f3f4f6; color: #6b7280; padding: 2px 8px; border-radius: 10px; }}
.pill-channel {{ font-size: 0.76rem; background: #eff6ff; color: #1d4ed8; padding: 2px 8px; border-radius: 10px; font-weight: 600; }}
.pill-action {{ font-size: 0.76rem; background: #fafafa; color: #374151; padding: 2px 8px; border-radius: 10px; border: 1px solid #f3f4f6; }}

/* ── Draft box ───────────────────────────────────────────────────── */
.draft-box {{ background: #f8fafc; border: 1px solid #e5e7eb; border-radius: 8px; padding: 11px 14px; position: relative; }}
.copy-btn {{
  position: absolute; top: 8px; right: 8px; font-size: 0.71rem; font-weight: 600;
  background: #e5e7eb; color: #374151; border: none; border-radius: 5px;
  padding: 3px 9px; cursor: pointer; transition: background 0.18s, color 0.18s; z-index: 1;
}}
.copy-btn:hover {{ background: #d1d5db; }}
.copy-btn.copied {{ background: #d1fae5; color: #065f46; }}
.draft-text {{
  font-family: inherit; font-size: 0.82rem; color: #374151;
  white-space: pre-wrap; word-break: break-word; line-height: 1.55; padding-right: 56px; margin: 0;
}}

/* ── Mark as sent ────────────────────────────────────────────────── */
.sent-row {{ display: flex; justify-content: flex-end; margin-top: 8px; }}
.sent-btn {{
  font-size: 0.69rem; font-weight: 600;
  background: #f3f4f6; color: #6b7280;
  border: 1px solid #e5e7eb; border-radius: 5px;
  padding: 3px 9px; cursor: pointer;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}}
.sent-btn:hover {{ background: #e5e7eb; color: #374151; }}
.sent-btn.sent {{ background: #d1fae5; color: #065f46; border-color: #6ee7b7; cursor: default; }}
.card.sent-card {{ border-color: #6ee7b7; box-shadow: 0 0 0 1.5px #6ee7b7 inset; }}
.sent-stat span {{ color: #34d399; }}
.sent-stat strong {{ color: #34d399; }}
.export-btn {{
  width: 100%; margin-top: 8px;
  background: #2a2e38; color: #9ca3af;
  border: 1px solid #374151; border-radius: 6px;
  padding: 6px 10px; font-size: 0.76rem;
  cursor: pointer; text-align: left;
  transition: background 0.12s, color 0.12s;
}}
.export-btn:hover {{ background: #374151; color: #f3f4f6; }}

/* ── City filter (Store Outreach tab) ────────────────────────────── */
.filter-bar {{ display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 18px; }}
.city-btn {{
  background: #f3f4f6; border: 1.5px solid transparent;
  border-radius: 20px; padding: 5px 15px; font-size: 0.79rem;
  font-weight: 500; cursor: pointer; transition: all 0.13s;
}}
.city-btn:hover {{ border-color: #d1d5db; }}
.city-btn.active {{ background: #1a1d23; color: #fff; border-color: #1a1d23; }}

.empty {{ color: #9ca3af; font-size: 0.9rem; text-align: center; padding: 40px 0; }}

/* ── Mobile ──────────────────────────────────────────────────────── */
@media (max-width: 768px) {{
  .banner {{ padding: 11px 16px; flex-wrap: wrap; gap: 6px; }}
  .banner-title {{ font-size: 0.85rem; }}
  .banner-right {{ gap: 12px; }}
  .layout {{ flex-direction: column; }}
  nav {{
    width: 100%; flex-direction: row; flex-wrap: wrap;
    padding: 10px 14px; gap: 6px; align-items: center;
  }}
  .nav-label {{ display: none; }}
  .stat {{ background: #2a2e38; border-radius: 8px; padding: 4px 10px; width: auto; font-size: 0.76rem; gap: 6px; }}
  .tab-btn {{ display: inline-block; width: auto; padding: 6px 13px; font-size: 0.81rem; }}
  main {{ padding: 14px 16px; }}
  .cards {{ grid-template-columns: 1fr; }}
  .re-grid, .dc-grid {{ grid-template-columns: 1fr; }}
  .lead-name {{ max-width: 120px; }}
  .funnel-badge {{ min-width: 74px; font-size: 0.68rem; }}
  .city-name {{ font-size: 0.95rem; }}
}}
</style>
</head>
<body>

<header class="banner">
  <span class="banner-title">Fleek Acquisition Pipeline &mdash; Daily Runsheet</span>
  <div class="banner-right">
    <span class="banner-value">
      {pipeline_value_str}<span class="banner-value-label">est. annual pipeline</span>
    </span>
    <span class="banner-date">{pretty_date}</span>
  </div>
</header>

<div class="layout">
<nav>
  <div class="nav-label">Summary</div>
  <div class="stat"><span>Total leads</span><strong>{total}</strong></div>
  <div class="stat"><span>Resellers</span><strong>{resellers}</strong></div>
  <div class="stat"><span>Stores</span><strong>{stores_n}</strong></div>
  <div class="stat"><span>DMs today</span><strong>{dms_today}</strong></div>
  <div class="stat"><span>Emails</span><strong>{email_count}</strong></div>
  <div class="stat"><span>Calls</span><strong>{call_count}</strong></div>
  {reengage_stat}
  {dual_stat}
  {day2_stat}
  <div class="stat sent-stat"><span>DMs sent today</span><strong><span id="sent-count">0</span>&thinsp;/&thinsp;{dms_today}</strong></div>
  <button class="export-btn" onclick="exportSent()">&#11015; Export sent list</button>
  <div class="nav-label">Views</div>
  <button class="tab-btn active" onclick="showTab('dms',this)">&#128172; DMs Today</button>
  <button class="tab-btn" onclick="showTab('stores',this)">&#9993;&#65039; Store Outreach</button>
  <button class="tab-btn" onclick="showTab('visit',this)">&#x1F4CD; Visit Planner</button>
</nav>

<main>

  {reengage_html}

  <div class="funnel-card">
    <h3>Pipeline Funnel</h3>
    {funnel}
  </div>

  {dual_html}

  <div id="tab-dms" class="tab-content active">
    <div class="tab-header">
      <h2>DMs Today</h2>
      <span class="tab-sub">{dms_today} queued</span>
    </div>
    <div class="cards">{dm_cards}</div>
  </div>

  <div id="tab-stores" class="tab-content">
    <div class="tab-header">
      <h2>Store Outreach</h2>
      <span class="tab-sub">{len(store_df)} stores</span>
    </div>
    <div class="filter-bar">
      <button class="city-btn active" onclick="filterCity(this,'')">All cities</button>
      {city_btns}
    </div>
    <div class="cards" id="store-cards">{store_cards}</div>
  </div>

  <div id="tab-visit" class="tab-content">
    <div class="tab-header">
      <h2>Visit Planner</h2>
      <span class="tab-sub">{visit_city_count} cit{"ies" if visit_city_count != 1 else "y"} &middot; {visit_store_count} stores</span>
    </div>
    {visit_html}
  </div>

</main>
</div>

<script>
function showTab(name, btn) {{
  document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  btn.classList.add('active');
}}

function filterCity(btn, city) {{
  document.querySelectorAll('#store-cards .card').forEach(card => {{
    card.classList.toggle('hidden', !(!city || card.dataset.city === city));
  }});
  document.querySelectorAll('.city-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}}

function toggleReengage() {{
  const body = document.getElementById('reengage-body');
  const toggle = document.getElementById('reengage-toggle');
  const hidden = body.style.display === 'none';
  body.style.display = hidden ? '' : 'none';
  toggle.innerHTML = hidden ? '&#9660; Hide' : '&#9654; Show';
}}

function toggleDual() {{
  const body = document.getElementById('dual-body');
  const toggle = document.getElementById('dual-toggle');
  const hidden = body.style.display === 'none';
  body.style.display = hidden ? '' : 'none';
  toggle.innerHTML = hidden ? '&#9660; Hide' : '&#9654; Show';
}}

function toggleCity(id) {{
  const body = document.getElementById('city-' + id);
  const chev = document.getElementById('chev-' + id);
  const hidden = body.style.display === 'none';
  body.style.display = hidden ? '' : 'none';
  chev.innerHTML = hidden ? '&#9660; Hide' : '&#9654; Show';
}}

function copyDraft(btn) {{
  const text = btn.nextElementSibling.textContent;
  const done = () => {{
    btn.textContent = 'Copied!';
    btn.classList.add('copied');
    setTimeout(() => {{ btn.textContent = 'Copy'; btn.classList.remove('copied'); }}, 1600);
  }};
  if (navigator.clipboard) {{
    navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
  }} else {{
    fallbackCopy(text, done);
  }}
}}

function fallbackCopy(text, cb) {{
  const ta = document.createElement('textarea');
  ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.focus(); ta.select();
  try {{ document.execCommand('copy'); cb(); }} catch(e) {{}}
  document.body.removeChild(ta);
}}

// ── Mark as sent ──────────────────────────────────────────────────
const SENT_KEY = 'fleek_sent_{today_str}';

function applySentState(btn, card) {{
  btn.textContent = 'Sent ✓';
  btn.classList.add('sent');
  card.classList.add('sent-card');
}}

function markSent(btn, leadId) {{
  const card = btn.closest('.card');
  const ids = JSON.parse(localStorage.getItem(SENT_KEY) || '[]');
  if (!ids.includes(leadId)) {{
    ids.push(leadId);
    localStorage.setItem(SENT_KEY, JSON.stringify(ids));
  }}
  applySentState(btn, card);
  updateSentCounter();
}}

function updateSentCounter() {{
  const ids = JSON.parse(localStorage.getItem(SENT_KEY) || '[]');
  document.getElementById('sent-count').textContent = ids.length;
}}

function exportSent() {{
  const ids = JSON.parse(localStorage.getItem(SENT_KEY) || '[]');
  const blob = new Blob([JSON.stringify(ids, null, 2)], {{type: 'application/json'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'sent_today.json';
  a.click();
  URL.revokeObjectURL(a.href);
}}

function initSent() {{
  const ids = JSON.parse(localStorage.getItem(SENT_KEY) || '[]');
  ids.forEach(id => {{
    const card = document.querySelector('.card[data-lead-id="' + id + '"]');
    if (!card) return;
    const btn = card.querySelector('.sent-btn');
    if (btn) applySentState(btn, card);
  }});
  updateSentCounter();
}}

initSent();
</script>
</body>
</html>"""

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
