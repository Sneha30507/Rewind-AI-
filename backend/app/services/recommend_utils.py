"""Pure vector helpers for 'related documents' (numpy only)."""

import numpy as np


def centroid(vectors: list[np.ndarray]) -> np.ndarray | None:
    """Average of unit vectors, re-normalised. None when there is nothing to average."""
    if not vectors:
        return None
    mean = np.mean(np.vstack([np.asarray(v, dtype=np.float32) for v in vectors]), axis=0)
    norm = float(np.linalg.norm(mean))
    return mean / norm if norm > 0 else None


def rank_related(target: np.ndarray, others: dict[int, np.ndarray], top_n: int, min_score: float) -> list[tuple[int, float]]:
    """(document_id, cosine similarity) of the closest documents, best first."""
    scored = []
    for doc_id, vec in others.items():
        if vec.shape != target.shape:
            continue
        score = float(np.dot(target, vec))
        if score >= min_score:
            scored.append((doc_id, round(score, 4)))
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored[:top_n]
