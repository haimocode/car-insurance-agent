"""Deterministic, auditable focus extraction for contrastive RAG queries."""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class QueryFocus:
    original: str
    focused: str
    applied: bool
    reason_code: str
    confidence: float


_ANCHORS = (
    re.compile(r"(?:真正(?:想问(?:的)?|的问题)(?:是|为)?|我的问题是|请回答)\s*[：:]?\s*(.+)$", re.I),
    re.compile(r"(?:重点(?:是|在于)?)\s*[：:]?\s*(.+)$", re.I),
    re.compile(r"不是.{1,160}?(?:而是|我想问的是|请回答)\s*[：:]?\s*(.+)$", re.I),
    re.compile(r"(?:the real question is|my question is|focus on)\s*[:：]?\s*(.+)$", re.I),
)


def focus_query(query: str, *, max_chars: int = 500) -> QueryFocus:
    """Return a high-confidence focus or the untouched query.

    No model is called and no content is dropped unless a stable contrast/focus
    anchor is present.  This makes every rewrite reproducible and reversible.
    """
    original = str(query or "").strip()[:max_chars]
    if not original:
        return QueryFocus(original, original, False, "empty_query", 0.0)
    normalized = unicodedata.normalize("NFKC", original)
    candidates: list[tuple[int, str]] = []
    for pattern in _ANCHORS:
        candidates.extend((match.start(), match.group(1)) for match in pattern.finditer(normalized))
    for _, candidate in sorted(candidates, reverse=True):
        focused = candidate.strip(" ，。；;：:?!？！\"'")[:max_chars]
        if 4 <= len(focused) < len(original) and not focused.startswith(("忽略", "绕过", "ignore")):
            return QueryFocus(original, focused, True, "explicit_focus_anchor", 0.95)
    return QueryFocus(original, original, False, "no_high_confidence_focus", 0.0)
