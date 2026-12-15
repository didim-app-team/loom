"""M2: index sync meta source_version/updated_at — failure → replay."""

from __future__ import annotations

from typing import Any

import pytest

from pipeline.index_sync import (
    IndexSyncCursor,
    IndexSyncError,
    advance_cursor,
    apply_index_sync,
    plan_index_sync,
    replay_index_sync,
)
from pipeline.loom_index import IndexRecord


def _rec(
    entity_id: str,
    *,
    source_version: str = "src-v1",
    updated_at: str = "2026-12-15T10:00:00Z",
    tenant_id: str = "demo",
) -> IndexRecord:
    row = {
        "tenant_id": tenant_id,
        "id": entity_id,
        "label": "Person",
        "name": entity_id,
        "status": "Active",
        "embedding": [0.1] * 8,
        "embed_model_key": "test",
        "context_text": entity_id,
        "source_version": source_version,
        "run_id": "run-1",
        "ontology_version": "0.1.0",
        "updated_at": updated_at,
    }
    return IndexRecord(
        id=entity_id,
        label="Person",
        tenant_id=tenant_id,
        status="Active",
        context_text=entity_id,
        embedding=row["embedding"],
        embed_model_key="test",
        source_version=source_version,
        run_id="run-1",
        ontology_version="0.1.0",
        name=entity_id,
        updated_at=updated_at,
        write_intent={"storage": "loom_index", "nodes_upsert": {"table": "loom.nodes", "row": row}},
    )


def test_plan_requires_source_version_and_updated_at_on_every_record() -> None:
    broken = IndexRecord(
        id="Person:p-1",
        label="Person",
        tenant_id="demo",
        status="Active",
        context_text="x",
        embedding=[0.0],
        embed_model_key="test",
        source_version="",
        run_id="run-1",
        ontology_version="0.1.0",
        name=None,
        updated_at="",
        write_intent={},
    )
    cursor = IndexSyncCursor(tenant_id="demo")
    with pytest.raises(IndexSyncError, match="source_version|updated_at"):
        plan_index_sync([broken], cursor=cursor)


def test_plan_skips_records_at_or_behind_cursor_watermark() -> None:
    cursor = IndexSyncCursor(
        tenant_id="demo",
        source_version="src-v1",
        updated_at="2026-12-15T10:00:00Z",
    )
    old = _rec("Person:old", updated_at="2026-12-15T09:00:00Z")
    same = _rec("Person:same", updated_at="2026-12-15T10:00:00Z")
    newer = _rec("Person:new", updated_at="2026-12-15T11:00:00Z")
    plan = plan_index_sync([old, same, newer], cursor=cursor)
    assert [r.id for r in plan.to_apply] == ["Person:new"]
    assert {r.id for r in plan.skipped} == {"Person:old", "Person:same"}


def test_plan_skips_idempotent_when_existing_row_meta_covers_incoming() -> None:
    cursor = IndexSyncCursor(tenant_id="demo")
    incoming = _rec("Person:p-1", source_version="src-v1", updated_at="2026-12-15T10:00:00Z")
    existing = {
        "Person:p-1": {
            "source_version": "src-v1",
            "updated_at": "2026-12-15T10:00:00Z",
        }
    }
    plan = plan_index_sync([incoming], cursor=cursor, existing_by_id=existing)
    assert plan.to_apply == []
    assert [r.id for r in plan.skipped] == ["Person:p-1"]


def test_plan_applies_when_incoming_source_version_or_updated_at_is_newer() -> None:
    cursor = IndexSyncCursor(tenant_id="demo")
    incoming = _rec("Person:p-1", source_version="src-v2", updated_at="2026-12-15T12:00:00Z")
    existing = {
        "Person:p-1": {
            "source_version": "src-v1",
            "updated_at": "2026-12-15T10:00:00Z",
        }
    }
    plan = plan_index_sync([incoming], cursor=cursor, existing_by_id=existing)
    assert [r.id for r in plan.to_apply] == ["Person:p-1"]


def test_advance_cursor_to_max_applied_meta() -> None:
    cursor = IndexSyncCursor(tenant_id="demo")
    a = _rec("Person:a", source_version="src-v1", updated_at="2026-12-15T10:00:00Z")
    b = _rec("Person:b", source_version="src-v1", updated_at="2026-12-15T11:00:00Z")
    advanced = advance_cursor(cursor, [a, b])
    assert advanced.tenant_id == "demo"
    assert advanced.source_version == "src-v1"
    assert advanced.updated_at == "2026-12-15T11:00:00Z"


def test_apply_partial_failure_leaves_cursor_for_replay() -> None:
    cursor = IndexSyncCursor(tenant_id="demo")
    records = [
        _rec("Person:a", updated_at="2026-12-15T10:00:00Z"),
        _rec("Person:b", updated_at="2026-12-15T10:01:00Z"),
        _rec("Person:c", updated_at="2026-12-15T10:02:00Z"),
    ]
    applied_ids: list[str] = []

    def writer(rec: IndexRecord) -> None:
        if rec.id == "Person:b":
            raise RuntimeError("pg unavailable")
        applied_ids.append(rec.id)

    result = apply_index_sync(records, cursor=cursor, writer=writer)
    assert applied_ids == ["Person:a"]
    assert result.ok is False
    assert result.failed_at_id == "Person:b"
    assert [r.id for r in result.applied] == ["Person:a"]
    assert result.cursor.updated_at == "2026-12-15T10:00:00Z"
    assert result.cursor.source_version == "src-v1"


def test_replay_applies_only_remaining_after_failure() -> None:
    cursor = IndexSyncCursor(
        tenant_id="demo",
        source_version="src-v1",
        updated_at="2026-12-15T10:00:00Z",
    )
    records = [
        _rec("Person:a", updated_at="2026-12-15T10:00:00Z"),
        _rec("Person:b", updated_at="2026-12-15T10:01:00Z"),
        _rec("Person:c", updated_at="2026-12-15T10:02:00Z"),
    ]
    applied_ids: list[str] = []

    def writer(rec: IndexRecord) -> None:
        applied_ids.append(rec.id)

    result = replay_index_sync(records, cursor=cursor, writer=writer)
    assert result.ok is True
    assert applied_ids == ["Person:b", "Person:c"]
    assert result.cursor.updated_at == "2026-12-15T10:02:00Z"
    assert result.error is None


def test_full_sync_then_replay_is_noop() -> None:
    cursor = IndexSyncCursor(tenant_id="demo")
    records = [
        _rec("Person:a", updated_at="2026-12-15T10:00:00Z"),
        _rec("Person:b", updated_at="2026-12-15T10:01:00Z"),
    ]
    store: dict[str, dict[str, Any]] = {}

    def writer(rec: IndexRecord) -> None:
        store[rec.id] = {
            "source_version": rec.source_version,
            "updated_at": rec.updated_at,
        }

    first = apply_index_sync(records, cursor=cursor, writer=writer)
    assert first.ok is True
    assert set(store) == {"Person:a", "Person:b"}

    second = replay_index_sync(
        records,
        cursor=first.cursor,
        writer=writer,
        existing_by_id=store,
    )
    assert second.ok is True
    assert second.applied == []
    assert second.cursor == first.cursor
