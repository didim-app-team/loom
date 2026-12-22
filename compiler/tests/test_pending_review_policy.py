"""pending_review_policy includes identity_ambiguous (ARCHITECTURE §5.4)."""

from __future__ import annotations

from compiler.artifacts import pending_review_policy


def test_pending_review_policy_includes_identity_ambiguous_as_er_pending() -> None:
    policy = pending_review_policy()
    assert policy["identity_ambiguous"] == "er_pending"


def test_schema_and_validation_reasons_use_pending_review_not_er() -> None:
    policy = pending_review_policy()
    for reason in ("unknown_type", "unknown_relationship", "validation_failure"):
        assert policy[reason] == "pending_review"
    assert policy["identity_ambiguous"] != policy["validation_failure"]


def test_pending_review_policy_never_discards() -> None:
    policy = pending_review_policy()
    assert policy["discard"] is False


def test_pending_review_policy_exact_contract() -> None:
    assert pending_review_policy() == {
        "unknown_type": "pending_review",
        "unknown_relationship": "pending_review",
        "validation_failure": "pending_review",
        "evidence_review": "pending_review",
        "identity_ambiguous": "er_pending",
        "discard": False,
    }
