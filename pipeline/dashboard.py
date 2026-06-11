"""
dashboard.py — Build a single-file HTML dashboard from the processed DataFrame.

Called by run.py after all other modules have run. Produces a self-contained
HTML file with no external dependencies — open it in any browser.
"""

import html
import pandas as pd
from pathlib import Path

STAGE_COLOURS = {
    "new":          ("#e0f0ff", "#1a6fb5"),
    "contacted":    ("#fff3cd", "#856404"),
    "warm":         ("#ffe0b2", "#bf5a00"),
    "negotiating":  ("#e8d5ff", "#6a1fa3"),
    "closed_won":   ("#d4edda", "#155724"),
    "closed_lost":  ("#f8d7da", "#721c24"),
}


def _stage_badge(stage: str) -> str:
    bg, fg = STAGE_COLOURS.get(stage, ("#eee", "#333"))
    return (
        f'<span style="background:{bg};color:{fg};padding:2px 9px;'
        f'border-radius:12px;font-size:0.78rem;font-weight:600;'
        f'text-transform:uppercase;letter-spacing:0.04em">'
        f'{html.escape(stage)}</span>'
    )


def _lead_card(row: pd.Series) -> str:
    name = html.escape(str(row.get("handle") or row.get("store_name") or row["lead_id"]))
    stage = str(row.get("stage", ""))
    badge = _stage_badge(stage)
    action = html.escape(str(row.get("next_action", "")))
    channel = html.escape(str(row.get("message_channel", "")))
    draft = html.escape(str(row.get("message_draft", "")))
    score = row.get("priority_score") or row.get("visit_priority")
    score_str = f"{score:.1f}" if pd.notna(score) else "—"
    city = html.escape(str(row.get("city_cluster") or row.get("city") or ""))
    city_tag = f'<span style="font-size:0.8rem;color:#888">📍 {city}</span>' if city and city != "nan" else ""

    already = row.get("already_handled", False)
    handled_tag = (
        '<span style="font-size:0.75rem;color:#aaa;margin-left:8px">(already handled)</span>'
        if already else ""
    )

    return f"""
    <div class="card" data-city="{html.escape(str(row.get('city_cluster') or ''))}">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong style="font-size:1rem">{name}</strong>{handled_tag}
        <div>{badge} <span style="font-size:0.8rem;color:#999;margin-left:6px">Score: {score_str}</span></div>
      </div>
      {city_tag}
      <div style="margin:8px 0;font-size:0.85rem;color:#555">
        <strong>Action:</strong> {action} &nbsp;·&nbsp; <strong>Via:</strong> {channel}
      </div>
      <div style="background:#f7f7f9;border-radius:6px;padding:10px;font-size:0.83rem;
                  white-space:pre-wrap;word-break:break-word;position:relative">
        <button onclick="navigator.clipboard.writeText(this.nextSibling.textContent)"
                style="position:absolute;top:6px;right:6px;font-size:0.72rem;
                       background:#eee;border:none;border-radius:4px;padding:2px 7px;
                       cursor:pointer">Copy</button>
        <span>{draft}</span>
      </div>
    </div>"""


def build_dashboard(df: pd.DataFrame, out_path: Path, today_str: str) -> None:
    total = len(df)
    resellers = (df["channel_type"] == "reseller").sum() if "channel_type" in df.columns else 0
    stores = (df["channel_type"] == "store").sum() if "channel_type" in df.columns else 0
    dms_today = int(df["dm_today"].sum()) if "dm_today" in df.columns else 0

    stage_counts = df["stage"].value_counts().to_dict() if "stage" in df.columns else {}
    stage_html = " &nbsp;·&nbsp; ".join(
        f"<strong>{k}</strong>: {v}" for k, v in sorted(stage_counts.items())
    )

    # --- DMs tab ---
    dm_df = df[df.get("dm_today", pd.Series(False, index=df.index))].copy() if "dm_today" in df.columns else pd.DataFrame()
    if not dm_df.empty and "priority_score" in dm_df.columns:
        dm_df = dm_df.sort_values("priority_score", ascending=False)
    dm_cards = "\n".join(_lead_card(row) for _, row in dm_df.iterrows()) if not dm_df.empty else "<p style='color:#aaa'>No DMs queued.</p>"

    # --- Store outreach tab ---
    store_df = df[
        (df.get("channel_type", pd.Series("", index=df.index)) == "store") &
        (~df["stage"].isin(["closed_won", "closed_lost"]))
    ].copy() if "channel_type" in df.columns else pd.DataFrame()
    if not store_df.empty:
        store_df = store_df.sort_values("visit_priority", ascending=False, na_position="last")

    # Collect unique cities for filter
    cities = sorted(
        {str(r.get("city_cluster") or "") for _, r in store_df.iterrows()}
        - {"", "nan", "unknown"}
    )
    city_buttons = "".join(
        f'<button class="city-btn" onclick="filterCity(\'{html.escape(c)}\')">{html.escape(c.title())}</button>'
        for c in cities
    )

    store_cards = "\n".join(_lead_card(row) for _, row in store_df.iterrows()) if not store_df.empty else "<p style='color:#aaa'>No store outreach queued.</p>"

    html_out = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fleek Pipeline — {today_str}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
          background: #f0f2f5; display: flex; min-height: 100vh; }}
  nav {{ width: 220px; background: #1a1d23; color: #ccc; padding: 24px 16px;
         flex-shrink: 0; position: sticky; top: 0; height: 100vh; overflow-y: auto; }}
  nav h1 {{ color: #fff; font-size: 1.1rem; margin-bottom: 4px; }}
  nav .date {{ font-size: 0.78rem; color: #666; margin-bottom: 24px; }}
  nav .stat {{ margin-bottom: 8px; font-size: 0.85rem; }}
  nav .stat strong {{ color: #fff; }}
  .tab-btn {{ display: block; width: 100%; text-align: left; background: none;
              border: none; color: #aaa; padding: 8px 10px; border-radius: 6px;
              cursor: pointer; font-size: 0.88rem; margin-top: 8px; }}
  .tab-btn.active, .tab-btn:hover {{ background: #2a2e38; color: #fff; }}
  main {{ flex: 1; padding: 28px 32px; overflow-y: auto; }}
  .stage-bar {{ background: #fff; border-radius: 10px; padding: 12px 18px;
                font-size: 0.82rem; color: #555; margin-bottom: 22px;
                box-shadow: 0 1px 4px rgba(0,0,0,.07); }}
  .tab-content {{ display: none; }}
  .tab-content.active {{ display: block; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(380px, 1fr)); gap: 16px; }}
  .card {{ background: #fff; border-radius: 10px; padding: 16px;
           box-shadow: 0 1px 4px rgba(0,0,0,.08); transition: box-shadow .15s; }}
  .card:hover {{ box-shadow: 0 3px 12px rgba(0,0,0,.12); }}
  .filter-bar {{ margin-bottom: 16px; display: flex; flex-wrap: wrap; gap: 8px; }}
  .city-btn {{ background: #eee; border: none; border-radius: 20px; padding: 5px 14px;
               font-size: 0.8rem; cursor: pointer; }}
  .city-btn:hover, .city-btn.active {{ background: #1a1d23; color: #fff; }}
  .card.hidden {{ display: none; }}
</style>
</head>
<body>
<nav>
  <h1>Fleek Pipeline</h1>
  <div class="date">{today_str}</div>
  <div class="stat"><strong>{total}</strong> total leads</div>
  <div class="stat"><strong>{resellers}</strong> resellers</div>
  <div class="stat"><strong>{stores}</strong> stores</div>
  <div class="stat"><strong>{dms_today}</strong> DMs today</div>
  <hr style="border-color:#2a2e38;margin:16px 0">
  <button class="tab-btn active" onclick="showTab('dms')">DMs Today</button>
  <button class="tab-btn" onclick="showTab('stores')">Store Outreach</button>
</nav>
<main>
  <div class="stage-bar">By stage: {stage_html}</div>

  <div id="tab-dms" class="tab-content active">
    <h2 style="margin-bottom:16px;font-size:1.1rem">DMs Today ({dms_today})</h2>
    <div class="cards">{dm_cards}</div>
  </div>

  <div id="tab-stores" class="tab-content">
    <h2 style="margin-bottom:12px;font-size:1.1rem">Store Outreach ({len(store_df)})</h2>
    <div class="filter-bar">
      <button class="city-btn active" onclick="filterCity('')">All cities</button>
      {city_buttons}
    </div>
    <div class="cards" id="store-cards">{store_cards}</div>
  </div>
</main>

<script>
function showTab(name) {{
  document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  event.target.classList.add('active');
}}

function filterCity(city) {{
  document.querySelectorAll('#store-cards .card').forEach(card => {{
    if (!city || card.dataset.city === city) {{
      card.classList.remove('hidden');
    }} else {{
      card.classList.add('hidden');
    }}
  }});
  document.querySelectorAll('.city-btn').forEach(btn => btn.classList.remove('active'));
  event.target.classList.add('active');
}}
</script>
</body>
</html>"""

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_out, encoding="utf-8")
