"""M2: 수동 승격·거절 최소 CLI — :PendingReview · loom.er_pending 조회/처리."""

from __future__ import annotations

import json
from typing import Any

import pytest

from compiler.artifacts import extract_schema
from pipeline.active import ConfirmedActive
from pipeline.er_pending import make_er_pending
from pipeline.pending import make_pending
from pipeline.rejected import STORAGE_REJECTED
from pipeline.review import (
    ReviewCliError,
    build_er_pending_list_sql,
    build_pending_review_list_cypher,
    list_review_queue,
    promote_review_item,
    reject_review_item,
)
from pipeline.review_cli import main as review_main
from pipeline.storage_route import STORAGE_ER_PENDING, STORAGE_PENDING_REVIEW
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
        ],
        relationships=[],
    )


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-review-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="src-v1",
        started_at="2026-12-15T12:00:00Z",
        tenant_id="demo",
    )


def test_list_queries_keep_storages_split() -> None:
    cypher = build_pending_review_list_cypher()
    assert "PendingReview" in cypher
    assert "store_id" in cypher
    assert "loom.er_pending" not in cypher

    sql = build_er_pending_list_sql()
    assert "loom.er_pending" in sql
    assert "loom.nodes" in sql
    assert "PendingReview" not in sql


def test_list_review_queue_merges_both_stores_without_mixing_storage() -> None:
    meta = _meta()
    pending = make_pending(
        reason="validation_failure",
        raw_type="Person",
        payload={"ext_id": "p-bad"},
        meta=meta,
        source_id="doc-1",
        pending_review_template="MERGE (p:PendingReview {fingerprint: $fingerprint})",
        created_at="2026-12-15T10:00:00Z",
    )
    er = make_er_pending(
        label="Person",
        entity_id="Person:p-ambig",
        properties={"ext_id": "p-ambig", "name": "Amb"},
        meta=meta,
        source_id="doc-2",
        created_at="2026-12-15T11:00:00Z",
    )
    queue = list_review_queue(pending_reviews=[pending], er_pending=[er])
    assert [item.storage for item in queue] == [
        STORAGE_PENDING_REVIEW,
        STORAGE_ER_PENDING,
    ]
    assert queue[0].key == pending.fingerprint
    assert queue[1].key == "Person:p-ambig"
    assert queue[0].write_intent["storage"] == STORAGE_PENDING_REVIEW
    assert queue[1].write_intent["storage"] == STORAGE_ER_PENDING


def test_promote_er_pending_uses_confirm_manual() -> None:
    schema = _schema()
    meta = _meta()
    er = make_er_pending(
        label="Person",
        entity_id="Person:p-ambig",
        properties={"ext_id": "p-ambig", "name": "Amb"},
        meta=meta,
        source_id="doc-2",
    )
    item = list_review_queue(er_pending=[er])[0]
    result = promote_review_item(item, schema=schema, meta=meta)
    assert isinstance(result.confirmed, ConfirmedActive)
    assert result.confirmed.promotion == "manual"
    assert result.confirmed.entity_id == "Person:p-ambig"
    assert result.clear_intent["storage"] == STORAGE_ER_PENDING
    assert result.clear_intent["er_pending_delete"]["table"] == "loom.er_pending"
    assert result.clear_intent["nodes_status"] == "Active"
    assert result.rejected is None


def test_reject_er_pending_writes_loom_rejected_not_hydra() -> None:
    schema = _schema()
    meta = _meta()
    er = make_er_pending(
        label="Person",
        entity_id="Person:p-ambig",
        properties={"ext_id": "p-ambig", "name": "Amb"},
        meta=meta,
        source_id="doc-2",
    )
    item = list_review_queue(er_pending=[er])[0]
    result = reject_review_item(item, schema=schema, meta=meta, reason="manual_reject")
    assert result.confirmed is None
    assert result.rejected is not None
    assert result.rejected.write_intent["storage"] == STORAGE_REJECTED
    assert "PendingReview" not in str(result.rejected.write_intent)
    assert result.clear_intent["er_pending_delete"]["id"] == "Person:p-ambig"
    assert result.clear_intent["nodes_delete"]["table"] == "loom.nodes"


def test_promote_pending_review_requires_corrected_entity() -> None:
    schema = _schema()
    meta = _meta()
    pending = make_pending(
        reason="validation_failure",
        raw_type="Person",
        payload={"name": "no-id"},
        meta=meta,
        source_id="doc-1",
    )
    item = list_review_queue(pending_reviews=[pending])[0]
    with pytest.raises(ReviewCliError, match="entity|corrected|properties"):
        promote_review_item(item, schema=schema, meta=meta)

    result = promote_review_item(
        item,
        schema=schema,
        meta=meta,
        entity={
            "type": "Person",
            "properties": {"ext_id": "p-fixed", "name": "Fixed"},
            "store_id": "hydra",
            "source_id": "doc-1",
        },
    )
    assert result.confirmed is not None
    assert result.confirmed.promotion == "manual"
    assert result.clear_intent["storage"] == STORAGE_PENDING_REVIEW
    assert "DETACH DELETE" in result.clear_intent["cypher"]
    assert result.clear_intent["params"]["fingerprint"] == pending.fingerprint


def test_reject_pending_review_to_rejected_and_clear_hydra() -> None:
    schema = _schema()
    meta = _meta()
    pending = make_pending(
        reason="unknown_type",
        raw_type="Alien",
        payload={"x": 1},
        meta=meta,
        source_id="doc-1",
    )
    item = list_review_queue(pending_reviews=[pending])[0]
    result = reject_review_item(item, schema=schema, meta=meta, reason="manual_reject")
    assert result.rejected is not None
    assert result.rejected.write_intent["storage"] == STORAGE_REJECTED
    assert result.clear_intent["storage"] == STORAGE_PENDING_REVIEW
    assert "DETACH DELETE" in result.clear_intent["cypher"]


def test_cli_list_json_and_promote_er(capsys: pytest.CaptureFixture[str]) -> None:
    meta = _meta()
    er = make_er_pending(
        label="Person",
        entity_id="Person:p-ambig",
        properties={"ext_id": "p-ambig", "name": "Amb"},
        meta=meta,
        source_id="doc-2",
    )
    snapshot = {
        "pending_reviews": [],
        "er_pending": [
            {
                "id": er.id,
                "label": er.label,
                "reason": er.reason,
                "properties": er.properties,
                "source_id": er.source_id,
                "candidate_scores": er.candidate_scores,
                "created_at": er.created_at,
            }
        ],
        "meta": {
            "run_id": meta.run_id,
            "store_id": meta.store_id,
            "ontology_version": meta.ontology_version,
            "backend": meta.backend,
            "source_version": meta.source_version,
            "started_at": meta.started_at,
        },
        "schema": _schema(),
    }
    code = review_main(["list", "--snapshot", json.dumps(snapshot)])
    assert code == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed[0]["storage"] == STORAGE_ER_PENDING
    assert listed[0]["key"] == "Person:p-ambig"

    code = review_main(
        [
            "promote",
            "--snapshot",
            json.dumps(snapshot),
            "--storage",
            STORAGE_ER_PENDING,
            "--id",
            "Person:p-ambig",
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "promote"
    assert out["confirmed"]["promotion"] == "manual"
    assert out["clear_intent"]["er_pending_delete"]["id"] == "Person:p-ambig"


def test_cli_live_er_pending_uses_loom_connection(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    import pipeline.review_cli as cli

    calls: list[tuple[str, tuple[Any, ...]]] = []

    class Conn:
        def __enter__(self) -> "Conn":
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

    monkeypatch.setattr(cli, "_connect", lambda dsn: Conn())
    monkeypatch.setattr(cli, "list_er_pending", lambda conn, store_id: calls.append(("list", (store_id,))) or [{"key": "Person:p1"}])
    monkeypatch.setattr(cli, "promote_er", lambda conn, store_id, key, *, review_id: calls.append(("promote", (store_id, key, review_id))))
    monkeypatch.setattr(cli, "reject_er", lambda conn, store_id, key, *, reason, review_id: calls.append(("reject", (store_id, key, reason, review_id))))

    assert review_main(["list", "--loom-dsn", "postgresql://x", "--store-id", "hydra"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"key": "Person:p1"}]
    base = ["--loom-dsn", "postgresql://x", "--store-id", "hydra", "--storage", STORAGE_ER_PENDING, "--id", "Person:p1", "--review-id", "eric-1"]
    assert review_main(["promote", *base]) == 0
    assert json.loads(capsys.readouterr().out) == {"action": "promote", "storage": "er_pending", "id": "Person:p1", "applied": "next hydra_load"}
    assert review_main(["reject", *base, "--reason", "not_same"]) == 0
    assert calls == [("list", ("hydra",)), ("promote", ("hydra", "Person:p1", "eric-1")), ("reject", ("hydra", "Person:p1", "not_same", "eric-1"))]
    assert review_main(["promote", "--loom-dsn", "postgresql://x", "--storage", STORAGE_PENDING_REVIEW, "--id", "fp"]) == 1


class _Hydra:
    def __init__(self, pages: list[list[list[Any]]] | None = None, marked: int = 1) -> None:
        self.pages, self.marked = list(pages or []), marked
        self.queries: list[tuple[str, dict[str, Any]]] = []

    def query(self, cypher: str, params: dict[str, Any]) -> dict[str, Any]:
        self.queries.append((cypher, params))
        if "SET p.decision" in cypher:
            return {"rows": [[{"type": "integer", "value": self.marked}]]}
        rows = self.pages.pop(0) if self.pages else []
        return {"rows": [[{"type": "string", "value": v} for v in row] for row in rows]}


def test_live_pending_review_list_skips_decided_and_pages() -> None:
    from pipeline.review import list_pending_review

    row = ["fp1", "validation_failure", "Person", '{"name": "x"}', "doc-1", "2026-12-23T00:00:00Z", "r1"]
    client = _Hydra(pages=[[row], []])
    items = list_pending_review(client, "hydra", page=1)
    assert items == [{"storage": "pending_review", "key": "fp1", "reason": "validation_failure", "raw_type": "Person", "payload": {"name": "x"}, "source_id": "doc-1", "created_at": "2026-12-23T00:00:00Z", "run_id": "r1"}]
    cypher, params = client.queries[0]
    assert "p.decision IS NULL" in cypher and params == {"store_id": "hydra", "skip": 0}
    assert client.queries[1][1]["skip"] == 1


def test_live_pending_review_mark_keeps_node_and_records_decision() -> None:
    from compiler.id_keys import physical_id
    from pipeline.review import mark_pending_review

    client = _Hydra()
    mark_pending_review(client, "hydra", "fp1", decision="rejected", review_id="eric-1")
    cypher, params = client.queries[0]
    assert "DELETE" not in cypher and "p.decision IS NULL" in cypher
    assert params["id"] == physical_id("hydra", "PendingReview", "fp1") and params["decision"] == "rejected" and params["by"] == "review:eric-1"
    with pytest.raises(LookupError):
        mark_pending_review(_Hydra(marked=0), "hydra", "fp1", decision="rejected", review_id="eric-1")


def test_cli_live_pending_review_reject_and_promote(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    import pipeline.review_cli as cli

    calls: list[tuple[Any, ...]] = []

    class Conn:
        def __enter__(self) -> "Conn":
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

    item = {"storage": "pending_review", "key": "fp1", "reason": "validation_failure", "raw_type": "Person", "payload": {"name": "x"}, "source_id": "doc-1", "created_at": "t", "run_id": "r1"}
    monkeypatch.setattr(cli, "_connect", lambda dsn: Conn())
    monkeypatch.setattr(cli, "_hydra", lambda url: "client")
    monkeypatch.setattr(cli, "_artifacts", lambda tenant, store: (_schema(), {}))
    monkeypatch.setattr(cli, "list_pending_review", lambda client, store_id: [item])
    monkeypatch.setattr(cli, "insert_rejected", lambda conn, store_id, rec, *, reason, review_id: calls.append(("rejected", store_id, rec["key"], reason, review_id)))
    monkeypatch.setattr(cli, "mark_pending_review", lambda client, store_id, fp, *, decision, review_id: calls.append(("mark", fp, decision, review_id)))
    monkeypatch.setattr(cli, "write_confirmed", lambda client, confirmed, **kw: calls.append(("write", confirmed.entity_id)))

    base = ["--hydra-url", "http://h", "--store-id", "hydra", "--storage", STORAGE_PENDING_REVIEW, "--id", "fp1", "--review-id", "eric-1"]
    assert review_main(["reject", *base, "--loom-dsn", "postgresql://x"]) == 0
    entity = json.dumps({"type": "Person", "properties": {"ext_id": "p-fixed", "name": "Fixed"}, "source_id": "doc-1"})
    assert review_main(["promote", *base, "--entity", entity]) == 0
    assert calls == [("rejected", "hydra", "fp1", "manual_reject", "eric-1"), ("mark", "fp1", "rejected", "eric-1"), ("write", "Person:p-fixed"), ("mark", "fp1", "promoted", "eric-1")]
    assert review_main(["promote", *base]) == 1
    assert review_main(["reject", *base]) == 1


def test_cli_reject_pending_review(capsys: pytest.CaptureFixture[str]) -> None:
    meta = _meta()
    pending = make_pending(
        reason="validation_failure",
        raw_type="Person",
        payload={"ext_id": ""},
        meta=meta,
        source_id="doc-1",
        created_at="2026-12-15T10:00:00Z",
    )
    snapshot = {
        "pending_reviews": [
            {
                "fingerprint": pending.fingerprint,
                "reason": pending.reason,
                "raw_type": pending.raw_type,
                "payload": pending.payload,
                "source_id": pending.source_id,
                "created_at": pending.created_at,
            }
        ],
        "er_pending": [],
        "meta": {
            "run_id": meta.run_id,
            "store_id": meta.store_id,
            "ontology_version": meta.ontology_version,
            "backend": meta.backend,
            "source_version": meta.source_version,
            "started_at": meta.started_at,
        },
        "schema": _schema(),
    }
    code = review_main(
        [
            "reject",
            "--snapshot",
            json.dumps(snapshot),
            "--storage",
            STORAGE_PENDING_REVIEW,
            "--id",
            pending.fingerprint,
            "--reason",
            "manual_reject",
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "reject"
    assert out["rejected"]["write_intent"]["storage"] == STORAGE_REJECTED
    assert "DETACH DELETE" in out["clear_intent"]["cypher"]
