"""Evidence retrieval (spec §8 retrieval). Two-tier, in-memory.

Tier 1: same-sender history (last few messages + how the user reacted).
Tier 2: if sparse, TF-IDF / small-embedding cosine over this user's history.

The LLM may ONLY cite IDs that this module returned — enforced later in
schema.finalize via the retrieved-id set.
"""

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .data_loader import MessageContext
from . import config

TOP_K = 5
GROUP_K = 2   # chosen: a couple of same-group look-alikes, not enough to swamp the sender's own history


class EvidenceRetriever:
    def __init__(self, message_history: pd.DataFrame, message_events: pd.DataFrame):
        self._history = message_history
        self._events = message_events
        self._merged = message_history.merge(
            message_events, on=["user_id", "message_id"], how="left"
        )

    def retrieve(self, ctx: MessageContext) -> list[dict]:
        """C9. Candidate evidence for one message, each tagged same_sender True/False:
        1. this user's history from the same sender / business, ranked by text
           similarity to the incoming message (recency breaks ties; recency only
           when the message has no text, e.g. voice);
        2. plus up to GROUP_K similar messages from OTHER senders in the same group
           (scam waves and repeated forwards usually come from several members);
        3. if still fewer than SPARSE_HISTORY, similar messages from the rest of
           this user's history."""
        user_hist = self._merged[self._merged["user_id"] == ctx.user_id]
        query = ctx.raw.get("message_text") or ""

        sender_user_id = ctx.sender.get("sender_user_id")
        business_id = ctx.business.get("business_id") or ctx.raw.get("business_id")
        if sender_user_id:
            mask = user_hist["sender_user_id"] == sender_user_id
        elif business_id:
            mask = user_hist["business_id"] == business_id
        else:
            mask = pd.Series(False, index=user_hist.index)
        same = self._rank(user_hist[mask], query, require_sim=False).head(TOP_K)
        picked = [self._to_record(r, True) for _, r in same.iterrows()]

        group_id = ctx.raw.get("group_id")
        if group_id:
            others = user_hist[(~mask) & (user_hist["group_id"] == group_id)]
            for _, r in self._rank(others, query, require_sim=True).head(GROUP_K).iterrows():
                picked.append(self._to_record(r, False))

        if len(picked) < config.SPARSE_HISTORY:
            seen = {p["message_id"] for p in picked}
            rest = user_hist[~user_hist["message_id"].isin(seen)]
            for _, r in self._rank(rest, query, require_sim=True).head(TOP_K - len(picked)).iterrows():
                picked.append(self._to_record(r, False))
        return picked

    @staticmethod
    def _rank(df: pd.DataFrame, query: str, require_sim: bool) -> pd.DataFrame:
        """Sort by TF-IDF cosine to `query` (desc), then recency (desc).
        require_sim=True drops rows with zero similarity (used for non-sender tiers)."""
        if df.empty:
            return df
        sims = [0.0] * len(df)
        if query.strip():
            try:
                vec = TfidfVectorizer(stop_words="english")
                m = vec.fit_transform(df["message_text"].fillna("").tolist() + [query])
                sims = cosine_similarity(m[-1], m[:-1]).flatten()
            except ValueError:
                pass
        ranked = df.assign(_sim=sims).sort_values(["_sim", "created_at"], ascending=[False, False])
        return ranked[ranked["_sim"] > 0] if require_sim else ranked

    @staticmethod
    def _to_int(value) -> int:
        if value is None or (isinstance(value, float) and pd.isna(value)) or value == "":
            return 0
        return int(float(value))

    @classmethod
    def _to_record(cls, row: pd.Series, same_sender: bool = True) -> dict:
        return {
            "same_sender": same_sender,
            "message_id": row.get("message_id", ""),
            "message_text": row.get("message_text", ""),
            "created_at": row.get("created_at", ""),
            "message_opened": cls._to_int(row.get("message_opened")),
            "message_replied": cls._to_int(row.get("message_replied")),
            "notification_dismissed": cls._to_int(row.get("notification_dismissed")),
            "muted_after_message": cls._to_int(row.get("muted_after_message")),
            "message_reported": cls._to_int(row.get("message_reported")),
        }

    @staticmethod
    def ids(candidates: list[dict]) -> set[str]:
        """The retrieved-id set used to validate the LLM's evidence claims."""
        return {c["message_id"] for c in candidates}
