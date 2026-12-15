"""Embedding contract for Hydra Postgres ``loom`` derived index (ARCHITECTURE §5.5)."""

from __future__ import annotations

from typing import Protocol, Sequence

EMBED_MODEL_KEY = "embeddinggemma-2:270m-mxfp8-text"
EMBED_DIM = 768


class EmbedDimensionError(ValueError):
    """Raised when an embedder returns a vector of the wrong length."""


class Embedder(Protocol):
    """Ollama (or test double) text → fixed-dim embedding."""

    def embed(self, text: str) -> Sequence[float]: ...


def embed_text(text: str, *, embedder: Embedder) -> list[float]:
    """Embed ``text`` and enforce ``EMBED_DIM`` (halfvec(768))."""
    vector = list(embedder.embed(text))
    if len(vector) != EMBED_DIM:
        raise EmbedDimensionError(
            f"embedding must have {EMBED_DIM} dims, got {len(vector)}"
        )
    return vector
