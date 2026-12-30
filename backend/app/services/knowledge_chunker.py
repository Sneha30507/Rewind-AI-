"""Split long text into overlapping chunks that end at paragraph / sentence boundaries."""

import re

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _units(text: str, size: int) -> list[str]:
    """Paragraphs, with over-long ones broken into sentences (and very long sentences hard-split)."""
    units: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= size:
            units.append(paragraph)
            continue
        for sentence in _SENTENCE_SPLIT.split(paragraph):
            sentence = sentence.strip()
            while len(sentence) > size:
                cut = sentence.rfind(" ", 0, size)
                cut = cut if cut > size // 2 else size
                units.append(sentence[:cut].strip())
                sentence = sentence[cut:].strip()
            if sentence:
                units.append(sentence)
    return units


def _tail(chunk: str, overlap: int) -> str:
    """The last ~overlap characters of a chunk, starting at a word boundary."""
    if overlap <= 0 or len(chunk) <= overlap:
        return ""
    tail = chunk[-overlap:]
    space = tail.find(" ")
    return tail[space + 1 :] if 0 <= space < len(tail) - 1 else tail


def chunk_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    overlap = min(overlap, size // 2)
    chunks: list[str] = []
    current = ""
    for unit in _units(text, size):
        joined = f"{current}\n\n{unit}" if current else unit
        if len(joined) <= size:
            current = joined
            continue
        if current:
            chunks.append(current)
            carry = _tail(current, overlap)
            current = f"{carry} {unit}".strip() if carry and len(carry) + len(unit) + 1 <= size else unit
        else:
            current = unit
    if current:
        chunks.append(current)
    return [c for c in chunks if c.strip()]
