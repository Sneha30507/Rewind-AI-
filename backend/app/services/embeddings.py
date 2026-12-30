"""Embedding providers. API keys come from backend settings only.

- "local":  offline hashed bag-of-words vectors. Free and private, but it matches WORDS, not meaning
            ("car" will not match "automobile"). Good for trying the feature without a key.
- "openai": real semantic embeddings from an OpenAI-compatible /embeddings endpoint.
"""

import re
import zlib
from dataclasses import dataclass

import httpx
import numpy as np

from app.core.config import Settings

LOCAL_DIM = 1024
BATCH_SIZE = 64

_STOPWORDS = frozenset(
    "a an and are as at be but by for from has have he her his i if in into is it its of on or our she so "
    "that the their them then there these they this to was we were what when where which who why will with "
    "you your do does did can could should would about how not no".split()
)
_TOKEN = re.compile(r"[a-z0-9]+")


class EmbeddingError(Exception):
    """Embedding failed. The message is safe to show to the user (never contains keys)."""


@dataclass(frozen=True)
class EmbeddingInfo:
    provider: str
    model: str
    is_semantic: bool
    default_min_score: float

    @property
    def signature(self) -> str:
        """Stored with every vector so vectors from different models are never compared."""
        return f"{self.provider}:{self.model}"


def _stem(word: str) -> str:
    """Very light stemming so 'employees' and 'employee' share one feature."""
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith(("sses", "xes", "ches", "shes")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        word = word[:-1]
    if word.endswith("ing") and len(word) - 3 >= 3:
        word = word[:-3]
    elif word.endswith("ed") and len(word) - 2 >= 3:
        word = word[:-2]
    return word


def _normalize(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (matrix / norms).astype(np.float32)


class LocalHashEmbedder:
    info = EmbeddingInfo("local", f"hash-{LOCAL_DIM}", False, 0.12)

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), LOCAL_DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            words = [_stem(w) for w in _TOKEN.findall(text.lower()) if w not in _STOPWORDS]
            features = words + [f"{a}_{b}" for a, b in zip(words, words[1:])]
            counts: dict[str, int] = {}
            for f in features:
                counts[f] = counts.get(f, 0) + 1
            for feature, count in counts.items():
                h = zlib.crc32(feature.encode("utf-8"))
                sign = 1.0 if (h >> 31) & 1 else -1.0
                out[row, h % LOCAL_DIM] += sign * (1.0 + np.log(count))
        return _normalize(out)


class OpenAIEmbedder:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._key = settings.openai_api_key
        self._url = settings.openai_base_url.rstrip("/") + "/embeddings"
        self._timeout = settings.llm_timeout_seconds
        self._transport = transport
        self.info = EmbeddingInfo("openai", settings.embedding_model, True, 0.25)
        self._model = settings.embedding_model

    def embed(self, texts: list[str]) -> np.ndarray:
        if not self._key:
            raise EmbeddingError("OPENAI_API_KEY is not set on the backend, so embeddings cannot be created.")
        vectors: list[list[float]] = []
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                for start in range(0, len(texts), BATCH_SIZE):
                    batch = texts[start : start + BATCH_SIZE]
                    resp = client.post(
                        self._url,
                        headers={"Authorization": f"Bearer {self._key}"},
                        json={"model": self._model, "input": batch},
                    )
                    if resp.status_code != 200:
                        raise EmbeddingError(f"The embedding provider returned an error (HTTP {resp.status_code}).")
                    data = sorted(resp.json()["data"], key=lambda d: d["index"])
                    if len(data) != len(batch):
                        raise EmbeddingError("The embedding provider returned an unexpected response.")
                    vectors.extend(d["embedding"] for d in data)
        except httpx.HTTPError as exc:
            raise EmbeddingError("Could not reach the embedding provider.") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingError("The embedding provider returned an unexpected response.") from exc
        return _normalize(np.asarray(vectors, dtype=np.float32))


def get_embedder(settings: Settings):
    """Dependency-style factory; tests replace this with a fake."""
    if settings.embedding_provider == "openai":
        return OpenAIEmbedder(settings)
    return LocalHashEmbedder()
