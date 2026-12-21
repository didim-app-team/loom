"""H4-1: 이름이 같아도 er_distinct_by 속성이 다르면 다른 개체 (충돌 아님)."""

from __future__ import annotations

from typing import Any

from compiler.artifacts import extract_schema
from pipeline.er import ActiveCandidate, resolve_entity


def _schema(distinct_by: list[str] | None) -> dict[str, Any]:
    hints = {"er_distinct_by": distinct_by} if distinct_by else {}
    return extract_schema(
        ontology_version="0.4.0",
        store_id="hydra",
        tenant_id="dart",
        entities=[
            {
                "name": "Person",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "name", "type": "string"},
                    {"name": "birth_ym", "type": "string"},
                ],
                "extract_hints": hints,
            }
        ],
        relationships=[],
    )


def _person(ext_id: str, birth_ym: str | None) -> dict[str, Any]:
    props: dict[str, Any] = {"ext_id": ext_id, "name": "김영국"}
    if birth_ym is not None:
        props["birth_ym"] = birth_ym
    return props


def _decide(incoming_birth: str | None, existing_birth: str | None, distinct_by: list[str] | None = ["birth_ym"]):
    cand = ActiveCandidate(id="Person:A", label="Person", properties=_person("00497631:김영국:196212", existing_birth))
    ent = {"type": "Person", "properties": _person("00296290:김영국:196702", incoming_birth)}
    return resolve_entity(ent, [cand], schema=_schema(distinct_by))


def test_different_birth_is_a_different_person() -> None:
    d = _decide("196702", "196212")
    assert (d.outcome, d.allow_active_merge) == ("unmatched", True)


def test_same_birth_stays_ambiguous() -> None:
    assert _decide("196212", "196212").outcome == "hard_conflict"


def test_missing_birth_on_either_side_stays_ambiguous() -> None:
    assert _decide(None, "196212").outcome == "hard_conflict"
    assert _decide("196702", "").outcome == "hard_conflict"


def test_without_hint_same_name_is_still_a_conflict() -> None:
    assert _decide("196702", "196212", distinct_by=None).outcome == "hard_conflict"
