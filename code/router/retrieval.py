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


class EvidenceRetriever:
    def __init__(self, message_history: pd.DataFrame, message_events: pd.DataFrame):
        self._history = message_history
        self._events = message_events
        self._merged = message_history.merge(
            message_events, on=["user_id", "message_id"], how="left"
        )

    def retrieve(self, ctx: MessageContext) -> list[dict]:
        """Return candidate evidence rows (id, text, reactions), recency-sorted.
        Tier 1 first; fall back to Tier 2 if fewer than config.SPARSE_HISTORY."""
        user_hist = self._merged[self._merged["user_id"] == ctx.user_id]

        sender_user_id = ctx.sender.get("sender_user_id")
        business_id = ctx.business.get("business_id") or ctx.raw.get("business_id")
        if sender_user_id:
            same_sender = user_hist[user_hist["sender_user_id"] == sender_user_id]
        elif business_id:
            same_sender = user_hist[user_hist["business_id"] == business_id]
        else:
            same_sender = user_hist.iloc[0:0]

        same_sender = same_sender.sort_values("created_at", ascending=False)
        candidates = same_sender.head(TOP_K)

        if len(candidates) < config.SPARSE_HISTORY:
            candidates = self._tfidf_fallback(ctx, user_hist)

        return [self._to_record(row) for _, row in candidates.iterrows()]

    def _tfidf_fallback(self, ctx: MessageContext, user_hist: pd.DataFrame) -> pd.DataFrame:
        """Tier 2: TF-IDF cosine similarity over this user's message history."""
        if user_hist.empty:
            return user_hist
        texts = user_hist["message_text"].fillna("").tolist()
        query = ctx.raw.get("message_text") or ""
        try:
            vectorizer = TfidfVectorizer(stop_words="english")
            matrix = vectorizer.fit_transform(texts + [query])
        except ValueError:
            return user_hist.iloc[0:0]
        sims = cosine_similarity(matrix[-1], matrix[:-1]).flatten()
        ranked = user_hist.assign(_similarity=sims).sort_values("_similarity", ascending=False)
        return ranked[ranked["_similarity"] > 0].head(TOP_K)

    @staticmethod
    def _to_int(value) -> int:
        if value is None or (isinstance(value, float) and pd.isna(value)) or value == "":
            return 0
        return int(float(value))

    @classmethod
    def _to_record(cls, row: pd.Series) -> dict:
        return {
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
