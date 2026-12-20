"""M2: Hydra ingest → extract → normalize → schema/validation pending path."""

from __future__ import annotations

from typing import Any

import pytest

from compiler.artifacts import extract_schema
from pipeline.extract import RuleExtractHints, extract_from_document
from pipeline.hydra_path import run_hydra_pre_er
from pipeline.ingest import IngestDocument, ingest_documents
from pipeline.normalize import normalize_extract
from pipeline.types import (
    BatchMeta,
    ExtractedEntity,
    ExtractedRelationship,
    ExtractPayload,
)


def _pilot_schema() -> dict[str, Any]:
    return extract_schema(
        ontology_version="0.1.0",
        store_id="hydra",
        tenant_id="demo",
        entities=[
            {
                "name": "Person",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "name", "type": "string"},
                ],
                "extract_hints": {"aliases": ["person", "employee"]},
            },
            {
                "name": "Organization",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "name", "type": "string"},
                ],
                "extract_hints": {"aliases": ["org", "company"]},
            },
        ],
        relationships=[
            {
                "name": "WORKS_AT",
                "from": "Person",
                "to": "Organization",
                "properties": [],
                "extract_hints": {"aliases": ["works at", "employed by"]},
            }
        ],
    )


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="src-v1",
        started_at="2026-12-15T00:00:00Z",
        tenant_id="demo",
    )


class _FakeLlm:
    def __init__(self, payload: ExtractPayload) -> None:
        self.calls = 0
        self._payload = payload

    def extract(self, *, text: str, schema: dict[str, Any]) -> ExtractPayload:
        self.calls += 1
        return self._payload


def test_ingest_stamps_source_ids() -> None:
    docs = ingest_documents(
        [
            {"source_id": "doc-1", "text": "hello", "fields": {"ext_id": "p1"}},
            IngestDocument(source_id="doc-2", text="x"),
        ]
    )
    assert [d.source_id for d in docs] == ["doc-1", "doc-2"]
    assert docs[0].fields["ext_id"] == "p1"


def test_rule_extract_maps_alias_and_fields() -> None:
    schema = _pilot_schema()
    doc = IngestDocument(
        source_id="d1",
        text="",
        fields={
            "type": "employee",
            "ext_id": "p-1",
            "name": "Ada",
        },
    )
    payload = extract_from_document(doc, schema=schema, llm=None)
    assert len(payload.entities) == 1
    assert payload.entities[0].type == "Person"
    assert payload.entities[0].properties == {"ext_id": "p-1", "name": "Ada"}


def test_rules_win_over_llm_on_same_id_keys() -> None:
    schema = _pilot_schema()
    doc = IngestDocument(
        source_id="d1",
        text="free text",
        fields={"type": "Person", "ext_id": "p-1", "name": "FromRule"},
    )
    llm = _FakeLlm(
        ExtractPayload(
            entities=[
                ExtractedEntity(
                    type="Person",
                    properties={"ext_id": "p-1", "name": "FromLlm"},
                )
            ],
            relationships=[],
        )
    )
    payload = extract_from_document(doc, schema=schema, llm=llm)
    assert llm.calls == 1
    assert len(payload.entities) == 1
    assert payload.entities[0].properties["name"] == "FromRule"


def test_normalize_ok_entity() -> None:
    schema = _pilot_schema()
    payload = ExtractPayload(
        entities=[
            ExtractedEntity(
                type="Person",
                properties={"ext_id": "p-1", "name": "Ada"},
            )
        ],
        relationships=[],
    )
    result = normalize_extract(payload, schema=schema, meta=_meta(), source_id="d1")
    assert len(result.ok_entities) == 1
    assert result.ok_entities[0]["store_id"] == "hydra"
    assert result.pending == []


def test_normalize_unknown_type_pending() -> None:
    schema = _pilot_schema()
    payload = ExtractPayload(
        entities=[
            ExtractedEntity(type="Alien", properties={"ext_id": "a-1"}),
        ],
        relationships=[],
    )
    result = normalize_extract(payload, schema=schema, meta=_meta(), source_id="d1")
    assert result.ok_entities == []
    assert len(result.pending) == 1
    assert result.pending[0].reason == "unknown_type"
    assert result.pending[0].raw_type == "Alien"
    assert result.pending[0].store_id == "hydra"
    assert result.pending[0].fingerprint


def test_normalize_validation_failure_missing_id_key() -> None:
    schema = _pilot_schema()
    payload = ExtractPayload(
        entities=[
            ExtractedEntity(type="Person", properties={"name": "NoKey"}),
        ],
        relationships=[],
    )
    result = normalize_extract(payload, schema=schema, meta=_meta(), source_id="d1")
    assert result.ok_entities == []
    assert result.pending[0].reason == "validation_failure"


def test_normalize_unknown_relationship() -> None:
    schema = _pilot_schema()
    payload = ExtractPayload(
        entities=[
            ExtractedEntity(
                type="Person", properties={"ext_id": "p-1", "name": "Ada"}
            ),
            ExtractedEntity(
                type="Organization", properties={"ext_id": "o-1", "name": "Acme"}
            ),
        ],
        relationships=[
            ExtractedRelationship(
                type="FRIEND_OF",
                from_type="Person",
                from_keys={"ext_id": "p-1"},
                to_type="Organization",
                to_keys={"ext_id": "o-1"},
                properties={},
            )
        ],
    )
    result = normalize_extract(payload, schema=schema, meta=_meta(), source_id="d1")
    assert len(result.ok_entities) == 2
    assert result.ok_relationships == []
    assert any(p.reason == "unknown_relationship" for p in result.pending)


def test_run_hydra_pre_er_routes_pending_and_ok() -> None:
    schema = _pilot_schema()
    docs = [
        IngestDocument(
            source_id="ok",
            text="",
            fields={"type": "Person", "ext_id": "p-1", "name": "Ada"},
        ),
        IngestDocument(
            source_id="bad-type",
            text="",
            fields={"type": "Widget", "ext_id": "w-1"},
        ),
        IngestDocument(
            source_id="bad-val",
            text="",
            fields={"type": "Person", "name": "MissingKey"},
        ),
    ]
    out = run_hydra_pre_er(
        docs,
        schema=schema,
        meta=_meta(),
        llm=None,
        pending_review_template=(
            "MERGE (p:PendingReview {fingerprint: $fingerprint, store_id: $store_id})\n"
            "SET p += $properties, p.store_id = $store_id"
        ),
    )
    assert len(out.ok_entities) == 1
    assert out.ok_entities[0]["properties"]["ext_id"] == "p-1"
    reasons = {p.reason for p in out.pending}
    assert reasons == {"unknown_type", "validation_failure"}
    for p in out.pending:
        assert p.write_intent["fingerprint"] == p.fingerprint
        assert p.write_intent["store_id"] == "hydra"
        assert "PendingReview" in p.write_intent["cypher"]


def test_reject_non_hydra_backend() -> None:
    schema = _pilot_schema()
    meta = BatchMeta(
        run_id="r",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="puppy",
        source_version="v",
        started_at="2026-12-15T00:00:00Z",
        tenant_id="demo",
    )
    with pytest.raises(ValueError, match="hydra"):
        run_hydra_pre_er([], schema=schema, meta=meta, llm=None)


def test_rule_extract_hints_helper_builds_alias_map() -> None:
    schema = _pilot_schema()
    hints = RuleExtractHints.from_schema(schema)
    assert hints.resolve_entity_type("employee") == "Person"
    assert hints.resolve_entity_type("company") == "Organization"
    assert hints.resolve_relationship_type("employed by") == "WORKS_AT"


def test_shared_relationship_alias_disambiguates_by_endpoints_and_keeps_canonical() -> None:
    schema = extract_schema(
        ontology_version="0.4.0",
        store_id="hydra",
        tenant_id="dart",
        entities=[
            {"name": "Organization", "id_keys": ["ext_id"], "properties": [{"name": "ext_id", "type": "string", "required": True}]},
            {"name": "Person", "id_keys": ["ext_id"], "properties": [{"name": "ext_id", "type": "string", "required": True}]},
        ],
        relationships=[
            {
                "name": "HOLDS_STAKE",
                "from": "Organization",
                "to": "Organization",
                "properties": [],
                "extract_hints": {"aliases": ["HOLDS_STAKE"]},
            },
            {
                "name": "PERSON_HOLDS_STAKE",
                "from": "Person",
                "to": "Organization",
                "properties": [],
                "extract_hints": {"aliases": ["HOLDS_STAKE"]},
            },
        ],
    )
    org_doc, person_doc = ingest_documents(
        [
            {
                "source_id": "s-org",
                "text": "",
                "fields": {
                    "rel_type": "HOLDS_STAKE",
                    "from_type": "Organization",
                    "to_type": "Organization",
                    "from_keys": {"ext_id": "I:111"},
                    "to_keys": {"ext_id": "00126380"},
                },
            },
            {
                "source_id": "s-person",
                "text": "",
                "fields": {
                    "rel_type": "HOLDS_STAKE",
                    "from_type": "Person",
                    "to_type": "Organization",
                    "from_keys": {"ext_id": "00126380:홍길동:197001"},
                    "to_keys": {"ext_id": "00126380"},
                },
            },
        ]
    )
    assert extract_from_document(org_doc, schema=schema, llm=None).relationships[0].type == "HOLDS_STAKE"
    assert extract_from_document(person_doc, schema=schema, llm=None).relationships[0].type == "PERSON_HOLDS_STAKE"


def _typed_schema() -> dict[str, Any]:
    return extract_schema(
        ontology_version="0.1.0",
        store_id="hydra",
        tenant_id="demo",
        entities=[
            {
                "name": "Filing",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "is_correction", "type": "bool"},
                    {"name": "amount", "type": "float"},
                ],
            }
        ],
        relationships=[],
    )


@pytest.mark.parametrize(
    "props, ok",
    [
        ({"ext_id": "1", "is_correction": False, "amount": 1.5}, True),
        ({"ext_id": "1", "amount": 3}, True),
        ({"ext_id": "1", "is_correction": "N"}, False),
        ({"ext_id": "1", "amount": True}, False),
        ({"ext_id": "1", "amount": "1.5"}, False),
    ],
)
def test_normalize_accepts_bool_and_float_properties(props: dict[str, Any], ok: bool) -> None:
    result = normalize_extract(
        ExtractPayload(entities=[ExtractedEntity(type="Filing", properties=props)], relationships=[]),
        schema=_typed_schema(),
        meta=_meta(),
        source_id="s",
    )
    assert (not result.pending) is ok
