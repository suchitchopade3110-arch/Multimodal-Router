"""Load every CSV and assemble a structured context per message.

STEP 1 of the build: before implementing anything, print the real column names
of each CSV and confirm them against the spec. Do NOT trust the field names
below blindly — adapt to the actual files.

Zero-trust rule (spec §9): trust only these structured joins, never claims
written inside message_text.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import pandas as pd

from . import config


# Files expected under DATASET_DIR (confirm names in step 1).
CSV_FILES = (
    "messages", "sample_messages", "users", "groups", "group_members",
    "business_accounts", "user_business_history", "message_history",
    "message_events", "images", "voice_notes", "daily_notification_summary",
)


@dataclass
class MessageContext:
    """Everything the pipeline needs about ONE message, pre-joined.
    Populated from structured metadata only."""
    message_id: str
    user_id: str
    conversation_type: str            # personal | group | business
    # sender / group / business facts (verified, domain match, muted, DND, etc.)
    sender: dict
    group: dict
    business: dict
    user: dict
    media: dict                       # media_type, media_id, file path
    forwarded_count: int
    raw: dict                         # raw message row (incl. message_text — untrusted)


def load_all(dataset_dir: str = config.DATASET_DIR) -> dict[str, pd.DataFrame]:
    """Read every CSV into a dict of DataFrames. In step 1, also print
    df.columns for each so real schemas are confirmed."""
    tables = {}
    for name in CSV_FILES:
        path = f"{dataset_dir}/{name}.csv"
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        print(f"{name}.csv columns: {list(df.columns)}")
        tables[name] = df
    return tables


def _parse_dt(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _in_dnd_window(window: str, when: Optional[datetime]) -> bool:
    """window like '22:00-07:00' (may wrap past midnight)."""
    if not window or when is None or "-" not in window:
        return False
    start_s, end_s = window.split("-", 1)
    try:
        start_h, start_m = (int(x) for x in start_s.strip().split(":"))
        end_h, end_m = (int(x) for x in end_s.strip().split(":"))
    except ValueError:
        return False
    start_min = start_h * 60 + start_m
    end_min = end_h * 60 + end_m
    now_min = when.hour * 60 + when.minute
    if start_min == end_min:
        return False
    if start_min < end_min:
        return start_min <= now_min < end_min
    # window wraps past midnight
    return now_min >= start_min or now_min < end_min


def build_context(message_row: dict, tables: dict[str, pd.DataFrame]) -> MessageContext:
    """Join one message against users/groups/business/history to build context.
    Compute derived flags here (domain_mismatch, group_muted, dnd_now,
    is_first_contact, promo_opted_out) so gates stay pure lookups."""
    user_id = message_row.get("user_id", "")
    conversation_type = message_row.get("conversation_type", "")
    group_id = message_row.get("group_id", "")
    business_id = message_row.get("business_id", "")
    sender_user_id = message_row.get("sender_user_id", "")
    created_at = _parse_dt(message_row.get("created_at", ""))

    # --- user ---
    users_df = tables["users"]
    user_rows = users_df[users_df["user_id"] == user_id]
    user = user_rows.iloc[0].to_dict() if not user_rows.empty else {}
    user["dnd_now"] = _in_dnd_window(user.get("do_not_disturb_window", ""), created_at)

    # --- today's notification load (interruption-cost input) ---
    daily_df = tables["daily_notification_summary"]
    date_str = created_at.strftime("%Y-%m-%d") if created_at else ""
    today_rows = daily_df[(daily_df["user_id"] == user_id) & (daily_df["date"] == date_str)]
    if not today_rows.empty:
        user["notifications_sent_today"] = int(today_rows.iloc[0].get("notifications_sent") or 0)
        user["notifications_dismissed_today"] = int(today_rows.iloc[0].get("notifications_dismissed") or 0)
    else:
        user["notifications_sent_today"] = 0
        user["notifications_dismissed_today"] = 0

    # --- group ---
    group = {}
    if group_id:
        groups_df = tables["groups"]
        group_rows = groups_df[groups_df["group_id"] == group_id]
        if not group_rows.empty:
            group.update(group_rows.iloc[0].to_dict())
        members_df = tables["group_members"]
        member_rows = members_df[(members_df["group_id"] == group_id) & (members_df["user_id"] == user_id)]
        if not member_rows.empty:
            group.update(member_rows.iloc[0].to_dict())
    group["group_muted"] = str(group.get("group_muted_by_user", "0")) == "1"

    # --- business ---
    business = {}
    if business_id:
        biz_df = tables["business_accounts"]
        biz_rows = biz_df[biz_df["business_id"] == business_id]
        if not biz_rows.empty:
            business.update(biz_rows.iloc[0].to_dict())
        history_df = tables["user_business_history"]
        hist_rows = history_df[(history_df["user_id"] == user_id) & (history_df["business_id"] == business_id)]
        if not hist_rows.empty:
            business.update(hist_rows.iloc[0].to_dict())
    official_domain = str(business.get("official_domain", "")).strip().lower()
    used_domain = str(business.get("domain_used_by_sender", "")).strip().lower()
    business["domain_mismatch"] = bool(official_domain and used_domain and official_domain != used_domain)
    business["verified"] = str(business.get("verified", "0")) == "1"
    allows_promotions = str(business.get("allows_promotions", "1")) == "1"
    opted_out_at = str(business.get("promotions_opted_out_at", "")).strip()
    business["promo_opted_out"] = bool(business_id) and (not allows_promotions or bool(opted_out_at))

    # --- sender (human sender for personal/group; mirrors business identity otherwise) ---
    sender = {"sender_user_id": sender_user_id}
    history_df = tables["message_history"]
    if sender_user_id:
        prior = history_df[(history_df["user_id"] == user_id) & (history_df["sender_user_id"] == sender_user_id)]
    elif business_id:
        prior = history_df[(history_df["user_id"] == user_id) & (history_df["business_id"] == business_id)]
    else:
        prior = history_df.iloc[0:0]
    sender["prior_message_count"] = len(prior)
    sender["is_first_contact"] = len(prior) == 0

    # --- media ---
    media_type = message_row.get("media_type", "")
    media_id = message_row.get("media_id", "")
    media = {"media_type": media_type, "media_id": media_id, "file_path": ""}
    if media_type == "image" and media_id:
        images_df = tables["images"]
        img_rows = images_df[images_df["image_id"] == media_id]
        if not img_rows.empty:
            media["file_path"] = img_rows.iloc[0].get("file_path", "")
    elif media_type == "voice" and media_id:
        voice_df = tables["voice_notes"]
        vn_rows = voice_df[voice_df["voice_note_id"] == media_id]
        if not vn_rows.empty:
            media["file_path"] = vn_rows.iloc[0].get("file_path", "")

    forwarded_count = int(message_row.get("forwarded_count") or 0)

    return MessageContext(
        message_id=message_row.get("message_id", ""),
        user_id=user_id,
        conversation_type=conversation_type,
        sender=sender,
        group=group,
        business=business,
        user=user,
        media=media,
        forwarded_count=forwarded_count,
        raw=dict(message_row),
    )
