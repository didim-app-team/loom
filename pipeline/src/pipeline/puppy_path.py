"""Puppy Stage1 entry guards — schema/catalog only; no ER/vector (ARCHITECTURE §1.12)."""

from __future__ import annotations

from pipeline.types import BatchMeta


class PuppyErVectorForbidden(ValueError):
    """Raised when Hydra-only ER/vector ops are invoked on a non-puppy assertion path."""


def assert_puppy_no_er_vector(meta: BatchMeta) -> None:
    """Document Puppy Stage1: no extract/ER/embedding. Call at puppy path entry.

    Does not deploy schema — that is a separate checklist item. This only asserts
    the backend is puppy so callers do not mix Hydra ER/vector into the path.
    """
    if meta.backend != "puppy":
        raise PuppyErVectorForbidden(
            "assert_puppy_no_er_vector requires backend='puppy' "
            "(Puppy 경로에 ER/벡터 없음 — Hydra-only)"
        )
