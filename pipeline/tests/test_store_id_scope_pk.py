"""M7: batch meta · MERGE · :PendingReview · loom PK/scope = store_id."""

from __future__ import annotations

from typing import Any

from compiler.artifacts import extract_schema
from pipeline.active import confirm_manual, plan_active_merge
from pipeline.index_sync import IndexSyncCursor, plan_index_sync
from pipeline.loom_index import index_entities_with_embeddings
from pipeline.normalize import normalize_extract
from pipeline.pending import fingerprint_for, make_pending
from pipeline.rejected import make_rejected
from pipeline.review import (
    build_er_pending_list_sql,
    build_pending_review_list_cypher,
)
from pipeline.types import BatchMeta, ExtractedEntity, ExtractPayload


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
            }
        ],
        relationships=[],
    )


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-store",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="sv-1",
        started_at="2026-12-18T00:00:00Z",
        tenant_id="demo",
    )


def test_batch_meta_requires_store_id_scope() -> None:
    meta = _meta()
    assert meta.store_id == "hydra"
    assert meta.tenant_id == "demo"  # membership meta only


def test_normalize_stamps_store_id_not_tenant_scope() -> None:
    result = normalize_extract(
        ExtractPayload(
            entities=[ExtractedEntity(type="Person", properties={"ext_id": "p1", "name": "Ada"})],
            relationships=[],
        ),
        schema=_schema(),
        meta=_meta(),
        source_id="src",
    )
    assert result.ok_entities[0]["store_id"] == "hydra"
    assert "tenant_id" not in result.ok_entities[0]


def test_pending_review_fingerprint_and_intent_use_store_id() -> None:
    fp = fingerprint_for(
        store_id="hydra",
        source_id="src",
        reason="unknown_type",
        raw_type="Alien",
        payload={},
    )
    rec = make_pending(
        reason="unknown_type",
        raw_type="Alien",
        payload={},
        meta=_meta(),
        source_id="src",
        pending_review_template=(
            "MERGE (p:PendingReview {fingerprint: $fingerprint, store_id: $store_id})\n"
            "SET p += $properties, p.store_id = $store_id"
        ),
    )
    assert rec.store_id == "hydra"
    assert rec.fingerprint == fp
    assert rec.write_intent["store_id"] == "hydra"
    assert "tenant_id" not in rec.write_intent


def test_active_merge_params_bind_store_id() -> None:
    schema = _schema()
    entity = {"type": "Person", "properties": {"ext_id": "p1", "name": "Ada"}}
    confirmed = confirm_manual(entity, schema=schema)
    plan = plan_active_merge(
        [confirmed],
        [],
        templates={
            "entities": {
                "Person": (
                    "UNWIND $rows AS row\n"
                    "MERGE (n:Person {store_id: $store_id, ext_id: row.keys.ext_id})\n"
                    "SET n += row.keys, n += row.properties, n.store_id = $store_id"
                )
            },
            "relationships": {},
        },
        schema=schema,
        meta=_meta(),
    )
    batch = plan.entity_batches["Person"]
    assert batch.params["store_id"] == "hydra"
    assert "tenant_id" not in batch.params


def test_loom_index_and_rejected_rows_use_store_id_pk() -> None:
    class _Emb:
        def embed(self, text: str) -> list[float]:
            return [0.1] * 768

    schema = _schema()
    meta = _meta()
    entities = [
        {
            "type": "Person",
            "properties": {"ext_id": "p1", "name": "Ada"},
            "store_id": "hydra",
            "source_id": "src",
        }
    ]
    records = index_entities_with_embeddings(
        entities,
        relationships=[],
        schema=schema,
        meta=meta,
        embedder=_Emb(),
        status="Active",
    )
    row = records[0].write_intent["nodes_upsert"]["row"]
    assert row["store_id"] == "hydra"
    assert "tenant_id" not in row
    assert records[0].store_id == "hydra"

    rejected = make_rejected(
        label="Person",
        entity_id="Person:p1",
        properties={"ext_id": "p1"},
        meta=meta,
        source_id="src",
    )
    assert rejected.store_id == "hydra"
    assert rejected.write_intent["rejected_insert"]["row"]["store_id"] == "hydra"


def test_index_sync_cursor_scopes_by_store_id() -> None:
    class _Emb:
        def embed(self, text: str) -> list[float]:
            return [0.2] * 768

    records = index_entities_with_embeddings(
        [
            {
                "type": "Person",
                "properties": {"ext_id": "p1", "name": "Ada"},
                "store_id": "hydra",
                "source_id": "src",
            }
        ],
        relationships=[],
        schema=_schema(),
        meta=_meta(),
        embedder=_Emb(),
    )
    plan = plan_index_sync(records, cursor=IndexSyncCursor(store_id="hydra"))
    assert len(plan.to_apply) == 1


def test_review_list_queries_scope_by_store_id() -> None:
    assert "$store_id" in build_pending_review_list_cypher()
    assert "tenant_id" not in build_pending_review_list_cypher()
    sql = build_er_pending_list_sql()
    assert "e.store_id" in sql
    assert "tenant_id" not in sql
