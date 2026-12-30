"""Conversation history with budget-aware compaction.

The caller (REPL / web) owns one ConversationHistory per conversation;
each turn appends a user/assistant text pair, and when the view exceeds
the pair or char budget, older pairs are compacted into a single summary
message (regenerated once per compaction, cached — never per view).
"""
from typing import Callable

MAX_SUMMARY_CHARS = 300


class ConversationHistory:
    """User/assistant text pairs; compacts to keep_pairs + a summary."""

    def __init__(self, max_pairs: int = 8, keep_pairs: int = 3,
                 max_chars: int = 6000,
                 summarizer: Callable[[str], str] | None = None):
        self._max_pairs = max_pairs
        self._keep_pairs = keep_pairs
        self._max_chars = max_chars
        self._summarizer = summarizer
        self._kept: list[tuple[str, str]] = []      # recent pairs, verbatim
        self._dropped: list[tuple[str, str]] = []   # compacted-away pairs
        self._summary_msg: dict | None = None        # cached at compaction
        self._compactions = 0

    def append_turn(self, user: str, assistant: str) -> None:
        """Add one user/assistant pair; compacts immediately if over budget."""
        self._kept.append((user, assistant))
        if self._over_budget():
            self._compact()

    def messages(self) -> list[dict]:
        """Current view: cached summary message + recent verbatim pairs."""
        view: list[dict] = []
        if self._summary_msg:
            view.append(self._summary_msg)
        for u, a in self._kept:
            view.append({"role": "user", "content": u})
            view.append({"role": "assistant", "content": a})
        return view

    def stats(self) -> dict:
        """Current-view stats: kept pairs, view chars, compaction count."""
        return {
            "pairs": len(self._kept),
            "chars": sum(len(m["content"]) for m in self.messages()),
            "compactions": self._compactions,
        }

    # ── compaction internals ──────────────────────────────────────

    def _over_budget(self) -> bool:
        kept_chars = sum(len(u) + len(a) for u, a in self._kept)
        summary_len = (len(self._summary_msg["content"])
                       if self._summary_msg else 0)
        return (len(self._kept) > self._max_pairs
                or kept_chars + summary_len > self._max_chars)

    def _compact(self) -> None:
        # Pair budget first: keep only the newest keep_pairs verbatim.
        while len(self._kept) > self._keep_pairs:
            self._dropped.append(self._kept.pop(0))
        # Char budget: drop the oldest while still over budget, but keep
        # at least the latest pair verbatim (floor of 1) — the most recent
        # exchange is the context "接着刚才说" needs; overshoot is bounded
        # by one turn. Nothing dropped -> no summary, keep it verbatim.
        while len(self._kept) > 1 and self._over_budget():
            self._dropped.append(self._kept.pop(0))
        if not self._dropped:
            return
        self._summary_msg = self._build_summary_msg()
        self._compactions += 1

    def _build_summary_msg(self) -> dict:
        """Summary message covering ALL dropped pairs so far (cached)."""
        if not self._dropped:
            return {"role": "user", "content": "[历史摘要](空)"}
        joined = "\n".join(f"用户:{u}\n回答:{a}" for u, a in self._dropped)
        if self._summarizer is not None:
            try:
                summary = (self._summarizer(joined) or "").strip()[
                    :MAX_SUMMARY_CHARS]
                # Empty LLM output must degrade to the mechanical note,
                # not an empty "[历史摘要] " that drops the turns silently.
                if summary:
                    return {"role": "user",
                            "content": f"[历史摘要] {summary}"}
            except Exception:  # noqa: BLE001 - degrade mechanically, never raise
                pass
        return {"role": "user", "content": self._mechanical_note()}

    def _mechanical_note(self) -> str:
        first_user = self._dropped[0][0][:60] if self._dropped else ""
        return (f"[历史摘要] 此前对话过长已省略"
                f"(共 {len(self._dropped)} 轮,涉及:{first_user})")
