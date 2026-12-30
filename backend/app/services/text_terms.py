"""Small, dependency-free text helpers shared by retrieval, recall and recommendations."""

import re
from collections import Counter

STOP_WORDS = frozenset("""
the and for with what was were this that from have has did does how who why when where about which can you your are any
all last show tell give find mere meri mera kya hai ko ka ki not but will would could should their there they them then
than also into more some such only other these those its our out one two let get got use used using been being his her
she him very much many most each both between over under after before while because just like make made need want
isme usme iska uska yeh woh aur ya se mein par
""".split())

_WORD = re.compile(r"[\w+#.-]{3,}")


def search_terms(text: str, limit: int = 6) -> list[str]:
    """Distinct meaningful words from a question, in order (stop words removed)."""
    terms: list[str] = []
    for word in _WORD.findall(text.lower()):
        word = word.strip(".-")
        if len(word) >= 3 and word not in STOP_WORDS and word not in terms:
            terms.append(word)
    return terms[:limit]


def like_pattern(term: str) -> str:
    """A LIKE pattern for `term` with the wildcard characters escaped (use with escape='\\\\')."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def keyword_score(terms: list[str], text: str) -> float:
    """Fraction of `terms` that appear in `text` (0..1)."""
    if not terms:
        return 0.0
    lowered = text.lower()
    return sum(1 for t in terms if t in lowered) / len(terms)


def term_counts(text: str, max_chars: int = 20_000) -> Counter:
    """Word frequencies for topic comparison (longer words only, stop words and numbers removed)."""
    counts: Counter = Counter()
    for word in _WORD.findall(text[:max_chars].lower()):
        word = word.strip(".-")
        if len(word) >= 4 and word not in STOP_WORDS and not word.isdigit():
            counts[word] += 1
    return counts
