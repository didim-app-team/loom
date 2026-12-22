"""Reason → storage routing (ARCHITECTURE §5.4).

스키마/`validation` → Hydra ``:PendingReview``;
``identity_ambiguous`` → Postgres ``loom`` (ER Pending).
저장 위치 혼용 금지.
"""

from __future__ import annotations

from typing import Mapping

STORAGE_PENDING_REVIEW = "pending_review"
STORAGE_ER_PENDING = "er_pending"

_DEFAULT_POLICY: dict[str, str | bool] = {
    "unknown_type": STORAGE_PENDING_REVIEW,
    "unknown_relationship": STORAGE_PENDING_REVIEW,
    "validation_failure": STORAGE_PENDING_REVIEW,
    "evidence_review": STORAGE_PENDING_REVIEW,
    "identity_ambiguous": STORAGE_ER_PENDING,
    "discard": False,
}


class StorageMixError(ValueError):
    """Raised when a reason is written to the wrong store."""


def route_reason(
    reason: str,
    *,
    policy: Mapping[str, str | bool] | None = None,
) -> str:
    """Return storage key for ``reason`` per ``pending_review_policy``."""
    pol = dict(_DEFAULT_POLICY if policy is None else policy)
    if reason not in pol or reason == "discard":
        raise ValueError(f"unknown reason: {reason!r}")
    target = pol[reason]
    if not isinstance(target, str):
        raise ValueError(f"invalid storage target for {reason!r}: {target!r}")
    if target not in (STORAGE_PENDING_REVIEW, STORAGE_ER_PENDING):
        raise ValueError(f"unsupported storage target {target!r} for {reason!r}")
    if pol.get("discard") is True:
        raise ValueError("pending_review_policy.discard must be false")
    return target


def require_storage(
    reason: str,
    expected: str,
    *,
    policy: Mapping[str, str | bool] | None = None,
) -> None:
    """Raise ``StorageMixError`` if ``reason`` does not route to ``expected``."""
    actual = route_reason(reason, policy=policy)
    if actual != expected:
        raise StorageMixError(
            f"reason {reason!r} routes to {actual!r}, not {expected!r} "
            "(저장 위치 혼용 금지)"
        )
