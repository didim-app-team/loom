"""Embedding contract for Hydra Postgres ``loom`` derived index (ARCHITECTURE §5.5)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Protocol, Sequence

EMBED_MODEL_KEY = "embeddinggemma-2:270m-mxfp8-text"
EMBED_DIM = 768

Poster = Callable[[str, dict[str, str], bytes], tuple[int, bytes]]


class EmbedDimensionError(ValueError):
    """Raised when an embedder returns a vector of the wrong length."""


class Embedder(Protocol):
    """Ollama (or test double) text → fixed-dim embedding."""

    def embed(self, text: str) -> Sequence[float]: ...


def _urllib_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _check_vec(vec: Sequence[float]) -> list[float]:
    out = [float(x) for x in vec]
    if len(out) != EMBED_DIM:
        raise EmbedDimensionError(
            f"embedding must have {EMBED_DIM} dims, got {len(out)}"
        )
    return out


class OllamaEmbedder:
    """HTTP ``POST /api/embed`` client supporting single and batch ``input``."""

    def __init__(
        self,
        host: str = "http://localhost:11434",
        *,
        model: str = EMBED_MODEL_KEY,
        post: Poster = _urllib_post,
    ) -> None:
        self._url = f"{host.rstrip('/')}/api/embed"
        self.model = model
        self._post = post

    def embed(self, text: str) -> list[float]:
        return self.embed_many([text])[0]

    def embed_many(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = {"model": self.model, "input": list(texts)}
        status, raw = self._post(
            self._url,
            {"Content-Type": "application/json"},
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )
        if not 200 <= status < 300:
            if len(texts) > 1:
                mid = len(texts) // 2
                return self.embed_many(texts[:mid]) + self.embed_many(texts[mid:])
            raise RuntimeError(f"Ollama /api/embed failed: HTTP {status}: {raw[:300]!r}")
        parsed = json.loads(raw.decode("utf-8"))
        embeddings = parsed.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise RuntimeError("Ollama /api/embed returned unexpected embeddings count")
        return [_check_vec(v) for v in embeddings]


def embed_text(text: str, *, embedder: Embedder) -> list[float]:
    """Embed ``text`` and enforce ``EMBED_DIM`` (halfvec(768))."""
    return _check_vec(embedder.embed(text))


def embed_texts(
    texts: Sequence[str],
    *,
    embedder: Any,
    batch_size: int = 128,
) -> list[list[float]]:
    """Batch-embed ``texts`` when ``embedder.embed_many`` exists; fallback to ``embed``."""
    if not texts:
        return []
    batch_fn = getattr(embedder, "embed_many", None)
    if callable(batch_fn):
        out: list[list[float]] = []
        step = max(1, int(batch_size))
        for start in range(0, len(texts), step):
            chunk = list(texts[start : start + step])
            vecs = batch_fn(chunk)
            if len(vecs) != len(chunk):
                raise RuntimeError("embed_many length mismatch")
            out.extend(_check_vec(v) for v in vecs)
        return out
    return [embed_text(t, embedder=embedder) for t in texts]
