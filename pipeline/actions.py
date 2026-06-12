"""
actions.py — Determine the next action for every active lead and draft the message.

This is the "what do we actually say?" module. Given a clean, classified, scored
DataFrame it adds three columns:
  next_action     — a short description of what the BDR should do
  message_draft   — the actual text to send (or talking points for a call)
  message_channel — dm | email | call

Message constraints:
  - Instagram DMs must stay under 300 characters (hard Instagram limit)
  - Store emails are 3 short paragraphs
  - Calls get a bullet-point talking track, not a script

Personalisation: we inject handle/store_name/contact_name/last_inbound_text
wherever we can. When last_inbound_text contains a common objection phrase,
we acknowledge it rather than ignoring it.
"""

import logging
import pandas as pd

logger = logging.getLogger(__name__)

# ── objection detection ──────────────────────────────────────────────────────
OBJECTION_PHRASES = [
    "another platform",
    "not interested",
    "too busy",
    "not right now",
    "no thanks",
    "already sorted",
    "happy with",
]


def _has_objection(text: str) -> bool:
    if not text or pd.isna(text):
        return False
    t = str(text).lower()
    return any(phrase in t for phrase in OBJECTION_PHRASES)


def _first_name(contact_name) -> str:
    if pd.isna(contact_name) or not str(contact_name).strip():
        return ""
    return str(contact_name).strip().split()[0]


# ── Message drafting — v1 vs v2 ──────────────────────────────────────────────
#
# v1 (current): personalised string templates. Each function below receives
# structured fields (handle, stage, last_inbound_text, city, etc.) and
# interpolates them into a fixed-shape message. Fast, deterministic, zero
# external dependencies — good enough to ship and validate the workflow.
#
# v2 (next): replace each _dm_* and _email_* function with a single Claude API
# call. The full lead context (handle, stage, score_reason, last_inbound_text,
# follower count, city, objection flag) is passed as a structured prompt and
# the model returns a ready-to-send message. This unlocks genuinely dynamic
# personalisation — referencing the lead's actual product range, reacting to
# the specific wording of their last reply — without any template maintenance.
# The call would live in a thin wrapper here; everything upstream and downstream
# stays identical.
#
# ── DM drafts (resellers) ─────────────────────────────────────────────────────

def _dm_new(handle: str) -> str:
    h = f"@{handle}" if handle else "there"
    msg = (
        f"Hey {h} — love what you've got listed. "
        f"We're Fleek, a wholesale platform for vintage & secondhand sellers. "
        f"Do you ever source stock wholesale? Happy to share more if useful 👋"
    )
    return msg[:300]


def _dm_followup(handle: str, last_text: str) -> str:
    h = f"@{handle}" if handle else "there"
    if last_text and not pd.isna(last_text) and str(last_text).strip():
        snippet = str(last_text).strip()[:60]
        msg = (
            f"Hey {h} — just circling back! You mentioned \"{snippet}...\" — "
            f"still happy to chat if the timing is better now 😊"
        )
    else:
        msg = (
            f"Hey {h} — just following up on my last message. "
            f"No pressure at all, but happy to chat if you're open to it!"
        )
    return msg[:300]


def _dm_warm_close(handle: str, last_text: str) -> str:
    h = f"@{handle}" if handle else "there"
    if _has_objection(str(last_text)):
        msg = (
            f"Hey {h} — totally get it, no rush. "
            f"When the timing is right we'd love to show you what we've got — "
            f"lots of sellers your size doing really well on Fleek 📦"
        )
    elif last_text and not pd.isna(last_text) and str(last_text).strip():
        snippet = str(last_text).strip()[:50]
        msg = (
            f"Hey {h} — re: \"{snippet}...\" — "
            f"ready to put together a first bundle whenever you are! "
            f"What quantities work best for you? 🙌"
        )
    else:
        msg = (
            f"Hey {h} — we've had a great chat so far! "
            f"Keen to get you set up with a first order — "
            f"what size bundle would work? Happy to be flexible 😊"
        )
    return msg[:300]


def _dm_negotiating(handle: str, last_text: str) -> str:
    h = f"@{handle}" if handle else "there"
    if _has_objection(str(last_text)):
        msg = (
            f"Hey {h} — just checking in. Happy to address any questions "
            f"before we finalise — what's the main thing holding you back? 🙏"
        )
    else:
        msg = (
            f"Hey {h} — just a nudge! "
            f"Want to get this over the line for you — any final questions? 🙌"
        )
    return msg[:300]


# ── Email drafts (stores) ─────────────────────────────────────────────────────

def _email_new_store(store_name: str, contact_name, city: str) -> str:
    name = _first_name(contact_name) or store_name or "there"
    city_str = f" in {city.strip()}" if city and not pd.isna(city) else ""
    return (
        f"Hi {name},\n\n"
        f"I came across {store_name or 'your store'}{city_str} and wanted to reach out. "
        f"We're Fleek — a wholesale platform connecting curated vintage & secondhand stock "
        f"with independent retailers. Given what you stock, I think there could be a great fit.\n\n"
        f"Would you be open to a quick call this week to explore? Happy to work around your schedule.\n\n"
        f"Best,\nFleek Team"
    )


def _email_followup_store(store_name: str, contact_name, last_text: str) -> str:
    name = _first_name(contact_name) or store_name or "there"
    touch_ref = ""
    if last_text and not pd.isna(last_text) and str(last_text).strip():
        touch_ref = f" — last time we spoke you mentioned \"{str(last_text).strip()[:60]}\""
    return (
        f"Hi {name},\n\n"
        f"Following up on my previous message{touch_ref}. "
        f"Still keen to connect and show you what we have available on Fleek.\n\n"
        f"Would a quick 15-minute call work this week? I can work around your schedule.\n\n"
        f"Best,\nFleek Team"
    )


def _email_warm_store(store_name: str, contact_name, city: str) -> str:
    name = _first_name(contact_name) or store_name or "there"
    city_str = city.strip() if city and not pd.isna(city) else "your area"
    return (
        f"Hi {name},\n\n"
        f"Great to have been in touch! I'd love to arrange a visit to "
        f"{store_name or 'the store'} in {city_str} — it'd be great to "
        f"show you some of the stock in person and understand what sells best for you.\n\n"
        f"Would later this week or early next week suit? Happy to suggest a couple of times.\n\n"
        f"Best,\nFleek Team"
    )


def _email_negotiating_store(store_name: str, contact_name, last_text: str) -> str:
    name = _first_name(contact_name) or store_name or "there"
    obj_line = ""
    if _has_objection(str(last_text)):
        obj_line = (
            f" I noticed you had some hesitation — happy to address that directly "
            f"and see if we can find terms that work for you."
        )
    return (
        f"Hi {name},\n\n"
        f"Just checking in on where we've got to.{obj_line} "
        f"We're keen to get {store_name or 'you'} set up and would love to finalise things.\n\n"
        f"Any questions or blockers I can help clear? Happy to jump on a quick call.\n\n"
        f"Best,\nFleek Team"
    )


# ── Call notes ────────────────────────────────────────────────────────────────

def _call_notes(store_name: str, contact_name, stage: str, last_text: str) -> str:
    name = _first_name(contact_name) or store_name or "lead"
    obj_note = ""
    if _has_objection(str(last_text)):
        obj_note = f"\n• Address objection: \"{str(last_text).strip()[:80]}\""
    return (
        f"Call prep — {name} ({store_name or 'store'}) [{stage}]\n"
        f"• Re-introduce Fleek and confirm interest\n"
        f"• Ask what's been selling well and what they're struggling to source\n"
        f"• Present bundle options and pricing\n"
        f"• Agree a next step (trial order / follow-up date)"
        f"{obj_note}"
    )


# ── Main dispatch ─────────────────────────────────────────────────────────────

def determine_actions(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add next_action, message_draft, and message_channel to every active lead.
    Closed leads get a stub so the columns always exist.
    """
    df = df.copy()
    next_actions = []
    message_drafts = []
    message_channels = []

    for _, row in df.iterrows():
        stage = row.get("stage", "new")
        ctype = row.get("channel_type", "reseller")
        handle = row.get("handle") or ""
        store_name = str(row.get("store_name") or "").strip()
        contact_name = row.get("contact_name")
        city = str(row.get("city") or "").strip()
        last_text = row.get("last_inbound_text")

        # Closed leads — no action needed
        if stage == "closed_won":
            next_actions.append("Nurture / upsell")
            message_drafts.append("Account already won — schedule QBR or check-in.")
            message_channels.append("email")
            continue
        if stage == "closed_lost":
            next_actions.append("No action")
            message_drafts.append("Lead lost — no outreach scheduled.")
            message_channels.append("none")
            continue

        # ── RESELLER ──
        if ctype == "reseller":
            if stage == "new":
                next_actions.append("Send first DM")
                message_drafts.append(_dm_new(handle))
                message_channels.append("dm")
            elif stage == "contacted":
                next_actions.append("Follow-up DM")
                message_drafts.append(_dm_followup(handle, last_text))
                message_channels.append("dm")
            elif stage == "warm":
                next_actions.append("Move toward close — DM")
                message_drafts.append(_dm_warm_close(handle, last_text))
                message_channels.append("dm")
            elif stage == "negotiating":
                next_actions.append("Nudge to close — DM")
                message_drafts.append(_dm_negotiating(handle, last_text))
                message_channels.append("dm")
            else:
                next_actions.append("Review manually")
                message_drafts.append("Check with BDR — stage unclear.")
                message_channels.append("dm")

        # ── STORE ──
        else:
            if stage == "new":
                next_actions.append("Send intro email")
                message_drafts.append(_email_new_store(store_name, contact_name, city))
                message_channels.append("email")
            elif stage == "contacted":
                next_actions.append("Email or call follow-up")
                message_drafts.append(_email_followup_store(store_name, contact_name, last_text))
                message_channels.append("email")
            elif stage == "warm":
                next_actions.append("Book visit or call")
                message_drafts.append(_email_warm_store(store_name, contact_name, city))
                message_channels.append("email")
            elif stage == "negotiating":
                next_actions.append("Check-in — address objections")
                # Negotiating stores might need a call more than an email
                has_phone = pd.notna(row.get("phone")) and str(row.get("phone", "")).strip() != ""
                if has_phone:
                    message_drafts.append(_call_notes(store_name, contact_name, stage, last_text))
                    message_channels.append("call")
                else:
                    message_drafts.append(_email_negotiating_store(store_name, contact_name, last_text))
                    message_channels.append("email")
                next_actions[-1] = "Call or email — check-in"
            else:
                next_actions.append("Review manually")
                message_drafts.append("Check with BDR — stage unclear.")
                message_channels.append("email")

    df["next_action"] = next_actions
    df["message_draft"] = message_drafts
    df["message_channel"] = message_channels

    dm_count = (df["message_channel"] == "dm").sum()
    email_count = (df["message_channel"] == "email").sum()
    call_count = (df["message_channel"] == "call").sum()
    logger.info(
        "Actions determined: %d DMs, %d emails, %d calls",
        dm_count, email_count, call_count,
    )

    return df
