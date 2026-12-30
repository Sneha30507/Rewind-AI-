"""Pure helpers for document summaries (no database, no network): splitting, JSON parsing, extractive fallback."""

import json
import re
from collections import Counter

from app.services.text_terms import STOP_WORDS

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n{2,}")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def split_sections(text: str, size: int = 12_000, max_sections: int = 8) -> list[str]:
    """Cut a long text into at most `max_sections` pieces of about `size` characters, on paragraph breaks.

    If the text needs more pieces than allowed, the pieces are sampled evenly so the summary still
    covers the beginning, middle and end of the document.
    """
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    pieces: list[str] = []
    current = ""
    for paragraph in re.split(r"\n{2,}", text):
        while len(paragraph) > size:  # a single huge paragraph
            if current:
                pieces.append(current)
                current = ""
            pieces.append(paragraph[:size])
            paragraph = paragraph[size:]
        if len(current) + len(paragraph) + 2 > size and current:
            pieces.append(current)
            current = paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    if current.strip():
        pieces.append(current)
    if len(pieces) <= max_sections:
        return pieces
    step = (len(pieces) - 1) / (max_sections - 1)
    return [pieces[round(i * step)] for i in range(max_sections)]


def _clean_list(value, limit: int, max_chars: int = 300) -> list[str]:
    if not isinstance(value, list):
        return []
    items = [str(v).strip().lstrip("-*• ").strip()[:max_chars] for v in value if str(v).strip()]
    return items[:limit]


def parse_summary_json(raw: str) -> dict | None:
    """Read the model's JSON answer. Returns None when it is not usable."""
    cleaned = _FENCE.sub("", raw.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    short = str(data.get("short_summary", "")).strip()
    detailed = str(data.get("detailed_summary", "")).strip()
    if not short and not detailed:
        return None
    return {
        "short_summary": short or detailed[:300],
        "detailed_summary": detailed or short,
        "key_points": _clean_list(data.get("key_points"), 10),
        "insights": _clean_list(data.get("insights"), 6),
    }


def fallback_from_plain_text(raw: str) -> dict:
    """The model ignored the JSON format: still keep what it wrote."""
    text = raw.strip()
    bullets = [ln.strip().lstrip("-*• ").strip() for ln in text.splitlines() if ln.strip().startswith(("-", "*", "•"))]
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    return {
        "short_summary": " ".join(sentences[:2])[:500] or text[:500],
        "detailed_summary": text,
        "key_points": bullets[:10],
        "insights": [],
    }


def extractive_summary(text: str) -> dict:
    """A real (non-LLM) summary: the most representative sentences by word frequency, plus frequent topics."""
    sentences = [s.strip().replace("\n", " ") for s in _SENTENCE_SPLIT.split(text) if len(s.strip()) >= 30]
    if not sentences:
        flat = " ".join(text.split())
        return {"short_summary": flat[:400], "detailed_summary": flat[:1500], "key_points": [], "insights": []}

    words = [w for w in re.findall(r"[a-zA-Z][a-zA-Z'-]{3,}", text.lower()) if w not in STOP_WORDS]
    freq = Counter(words)
    if not freq:
        return {"short_summary": sentences[0][:400], "detailed_summary": " ".join(sentences[:6])[:1500],
                "key_points": [], "insights": []}
    top_freq = freq.most_common(1)[0][1]

    def score(sentence: str) -> float:
        tokens = [w for w in re.findall(r"[a-zA-Z][a-zA-Z'-]{3,}", sentence.lower()) if w not in STOP_WORDS]
        if not tokens:
            return 0.0
        return sum(freq[t] / top_freq for t in tokens) / (len(tokens) ** 0.5)

    ranked = sorted(range(len(sentences)), key=lambda i: score(sentences[i]), reverse=True)

    def pick(n: int) -> list[str]:
        return [sentences[i] for i in sorted(ranked[:n])]  # keep document order

    topics = [w for w, _ in freq.most_common(6)]
    return {
        "short_summary": " ".join(pick(2))[:500],
        "detailed_summary": " ".join(pick(8))[:2500],
        "key_points": [s[:220] for s in pick(5)],
        "insights": [f"Most frequent topics: {', '.join(topics)}."] if topics else [],
    }
