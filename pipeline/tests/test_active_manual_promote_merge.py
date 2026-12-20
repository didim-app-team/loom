"""M2: Active 수동 승격; 확정분만 Hydra 일괄 MERGE 후 인덱스 동기화."""

from __future__ import annotations

from typing import Any

import pytest

from compiler.artifacts import extract_schema, hydra_load_templates
from compiler.id_keys import relationship_physical_id
from pipeline.active import (
    ActiveLoadError,
    ActiveMergeBatch,
    confirm_from_er,
    confirm_manual,
    merge_confirmed_then_sync,
    plan_active_merge,
)
from pipeline.er import ErDecision
from pipeline.index_sync import IndexSyncCursor
from pipeline.loom_index import IndexRecord
from pipeline.types import BatchMeta


def _schema() -> dict[str, Any]:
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
            },
            {
                "name": "Organization",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "name", "type": "string"},
                ],
            },
        ],
        relationships=[
            {
                "name": "WORKS_AT",
                "from": "Person",
                "to": "Organization",
                "properties": [],
            },
        ],
    )


def _templates(schema: dict[str, Any]) -> dict[str, Any]:
    return hydra_load_templates(
        ontology_version=schema["ontology_version"],
        store_id=schema["store_id"],
        tenant_id=schema.get("tenant_id"),
        entities=schema["entities"],
        relationships={
            name: {
                "from": rel["from"],
                "to": rel["to"],
                "from_id_keys": schema["entities"][rel["from"]]["id_keys"],
                "to_id_keys": schema["entities"][rel["to"]]["id_keys"],
            }
            for name, rel in schema["relationships"].items()
        },
    )


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-active-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="src-v2",
        started_at="2026-12-15T12:00:00Z",
        tenant_id="demo",
    )


def _person(*, ext_id: str, name: str = "Ada") -> dict[str, Any]:
    return {
        "type": "Person",
        "properties": {"ext_id": ext_id, "name": name},
        "store_id": "hydra",
        "source_id": "doc-1",
    }


def _org(*, ext_id: str, name: str = "Acme") -> dict[str, Any]:
    return {
        "type": "Organization",
        "properties": {"ext_id": ext_id, "name": name},
        "store_id": "hydra",
        "source_id": "doc-1",
    }


def _index_rec(entity_id: str, *, updated_at: str = "2026-12-15T12:00:00Z") -> IndexRecord:
    row = {
        "store_id": "hydra",
        "id": entity_id,
        "label": "Person" if entity_id.startswith("Person:") else "Organization",
        "name": entity_id,
        "status": "Active",
        "embedding": [0.1] * 8,
        "embed_model_key": "test",
        "context_text": entity_id,
        "source_version": "src-v2",
        "run_id": "run-active-1",
        "ontology_version": "0.1.0",
        "updated_at": updated_at,
    }
    return IndexRecord(
        id=entity_id,
        label=row["label"],
        store_id="hydra",
        status="Active",
        context_text=entity_id,
        embedding=row["embedding"],
        embed_model_key="test",
        source_version="src-v2",
        run_id="run-active-1",
        ontology_version="0.1.0",
        name=entity_id,
        updated_at=updated_at,
        write_intent={"storage": "loom_index", "nodes_upsert": {"table": "loom.nodes", "row": row}},
    )


def test_confirm_from_er_requires_allow_active_merge() -> None:
    entity = _person(ext_id="p-1")
    blocked = ErDecision(
        outcome="mid_band",
        allow_active_merge=False,
        matched_id="Person:p-0",
        match_via="embedding",
        reason="identity_ambiguous",
    )
    with pytest.raises(ActiveLoadError, match="manual|allow_active_merge|confirm"):
        confirm_from_er(entity, decision=blocked, schema=_schema())


def test_confirm_from_er_id_keys_match_becomes_confirmed() -> None:
    entity = _person(ext_id="p-1")
    decision = ErDecision(
        outcome="active_merge",
        allow_active_merge=True,
        matched_id="Person:p-1",
        match_via="id_keys",
    )
    confirmed = confirm_from_er(entity, decision=decision, schema=_schema())
    assert confirmed.promotion == "er_id_keys"
    assert confirmed.entity["properties"]["ext_id"] == "p-1"
    assert confirmed.allow_hydra_merge is True


def test_confirm_manual_promotes_pending_without_er_allow() -> None:
    entity = _person(ext_id="p-ambig", name="Ambiguous")
    confirmed = confirm_manual(entity, schema=_schema(), reason="identity_ambiguous")
    assert confirmed.promotion == "manual"
    assert confirmed.allow_hydra_merge is True


def test_plan_active_merge_refuses_empty_confirmed_set() -> None:
    schema = _schema()
    with pytest.raises(ActiveLoadError, match="confirmed"):
        plan_active_merge(
            [],
            relationships=[],
            templates=_templates(schema),
            schema=schema,
            meta=_meta(),
        )


def test_plan_active_merge_builds_batch_cypher_for_confirmed_only() -> None:
    schema = _schema()
    templates = _templates(schema)
    person = confirm_from_er(
        _person(ext_id="p-1"),
        decision=ErDecision(outcome="unmatched", allow_active_merge=True),
        schema=schema,
    )
    org = confirm_from_er(
        _org(ext_id="o-1"),
        decision=ErDecision(outcome="unmatched", allow_active_merge=True),
        schema=schema,
    )
    rel = {
        "type": "WORKS_AT",
        "from_type": "Person",
        "from_keys": {"ext_id": "p-1"},
        "to_type": "Organization",
        "to_keys": {"ext_id": "o-1"},
        "properties": {},
    }
    plan = plan_active_merge(
        [person, org],
        relationships=[rel],
        templates=templates,
        schema=schema,
        meta=_meta(),
    )
    assert set(plan.entity_batches) == {"Person", "Organization"}
    person_batch = plan.entity_batches["Person"]
    assert isinstance(person_batch, ActiveMergeBatch)
    assert person_batch.storage == "hydra_active"
    assert "MERGE (n {id: row.id})" in person_batch.cypher
    assert "SET n:Person" in person_batch.cypher
    person_row = person_batch.params["rows"][0]
    assert person_row["store_id"] == "hydra" and person_row["ext_id"] == "p-1"
    assert "WORKS_AT" in plan.relationship_batches
    works = plan.relationship_batches["WORKS_AT"]
    assert "MERGE (a)-[r:WORKS_AT {id: row.id}]->(b)" in works.cypher
    org_row = plan.entity_batches["Organization"].params["rows"][0]
    edge = works.params["rows"][0]
    assert edge["from_id"] == person_row["id"] and edge["to_id"] == org_row["id"]
    assert edge["id"] == relationship_physical_id("hydra", "WORKS_AT", edge["from_id"], edge["to_id"])
    assert edge["store_id"] == "hydra"


def test_merge_confirmed_then_sync_skips_index_when_merge_fails() -> None:
    schema = _schema()
    templates = _templates(schema)
    confirmed = [
        confirm_from_er(
            _person(ext_id="p-1"),
            decision=ErDecision(outcome="unmatched", allow_active_merge=True),
            schema=schema,
        )
    ]
    index_records = [_index_rec("Person:p-1")]
    merged: list[str] = []
    indexed: list[str] = []

    def merge_writer(batch: ActiveMergeBatch) -> None:
        merged.append(batch.label)
        raise RuntimeError("hydra down")

    def index_writer(record: IndexRecord) -> None:
        indexed.append(record.id)

    result = merge_confirmed_then_sync(
        confirmed,
        relationships=[],
        index_records=index_records,
        templates=templates,
        schema=schema,
        meta=_meta(),
        cursor=IndexSyncCursor(store_id="hydra"),
        merge_writer=merge_writer,
        index_writer=index_writer,
    )
    assert result.ok is False
    assert result.merge_error
    assert indexed == []
    assert result.index_sync is None


def test_merge_confirmed_then_sync_applies_index_only_after_merge_ok() -> None:
    schema = _schema()
    templates = _templates(schema)
    confirmed = [
        confirm_from_er(
            _person(ext_id="p-1"),
            decision=ErDecision(outcome="active_merge", allow_active_merge=True, match_via="id_keys"),
            schema=schema,
        ),
        confirm_manual(_org(ext_id="o-1"), schema=schema),
    ]
    index_records = [_index_rec("Person:p-1"), _index_rec("Organization:o-1")]
    merged_labels: list[str] = []
    indexed: list[str] = []

    def merge_writer(batch: ActiveMergeBatch) -> None:
        merged_labels.append(batch.label)

    def index_writer(record: IndexRecord) -> None:
        indexed.append(record.id)

    result = merge_confirmed_then_sync(
        confirmed,
        relationships=[
            {
                "type": "WORKS_AT",
                "from_type": "Person",
                "from_keys": {"ext_id": "p-1"},
                "to_type": "Organization",
                "to_keys": {"ext_id": "o-1"},
                "properties": {},
            }
        ],
        index_records=index_records,
        templates=templates,
        schema=schema,
        meta=_meta(),
        cursor=IndexSyncCursor(store_id="hydra"),
        merge_writer=merge_writer,
        index_writer=index_writer,
    )
    assert result.ok is True
    assert set(merged_labels) >= {"Person", "Organization", "WORKS_AT"}
    assert set(indexed) == {"Person:p-1", "Organization:o-1"}
    assert result.index_sync is not None
    assert result.index_sync.ok is True
    assert result.index_sync.cursor.source_version == "src-v2"


def test_merge_refuses_index_records_outside_confirmed_set() -> None:
    schema = _schema()
    templates = _templates(schema)
    confirmed = [
        confirm_from_er(
            _person(ext_id="p-1"),
            decision=ErDecision(outcome="unmatched", allow_active_merge=True),
            schema=schema,
        )
    ]
    with pytest.raises(ActiveLoadError, match="confirmed|index"):
        merge_confirmed_then_sync(
            confirmed,
            relationships=[],
            index_records=[_index_rec("Person:p-1"), _index_rec("Person:p-sneak")],
            templates=templates,
            schema=schema,
            meta=_meta(),
            cursor=IndexSyncCursor(store_id="hydra"),
            merge_writer=lambda _b: None,
            index_writer=lambda _r: None,
        )
