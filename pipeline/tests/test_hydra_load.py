"""ingest → pre-ER → ER(Hydra 후보) → Active MERGE (소스 무관, 네트워크 없음)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from compiler.artifacts import extract_schema
from pipeline.hydra_client import decode_rows
from pipeline.hydra_load import main, run_hydra_load
from pipeline.types import BatchMeta


def _schema(event_hints: dict[str, Any] | None = None) -> dict[str, Any]:
    props = [
        {"name": "ext_id", "type": "string", "required": True},
        {"name": "name", "type": "string"},
    ]
    return extract_schema(
        ontology_version="0.1.0",
        store_id="hydra",
        tenant_id="demo",
        entities=[
            {"name": "Person", "id_keys": ["ext_id"], "properties": props},
            {"name": "Organization", "id_keys": ["ext_id"], "properties": props},
            {
                "name": "Event",
                "id_keys": ["ext_id"],
                "properties": props,
                "extract_hints": event_hints or {},
            },
        ],
        relationships=[
            {"name": "WORKS_AT", "from": "Person", "to": "Organization", "properties": []}
        ],
    )


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="r1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="v",
        started_at="2026-12-20T00:00:00Z",
        tenant_id="demo",
    )


def _node(source_id: str, label: str, ext_id: str, name: str) -> dict[str, Any]:
    return {"source_id": source_id, "text": "", "fields": {"type": label, "ext_id": ext_id, "name": name}}


def _edge(source_id: str, person: str, org: str) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "text": "",
        "fields": {
            "rel_type": "WORKS_AT",
            "from_type": "Person",
            "to_type": "Organization",
            "from_keys": {"ext_id": person},
            "to_keys": {"ext_id": org},
        },
    }


DOCS = [
    _node("s1", "Person", "p1", "Ada"),
    _node("s2", "Organization", "o1", "Acme"),
    _edge("s3", "p1", "o1"),
]


def _typed(value: Any) -> dict[str, Any]:
    return {"type": "string", "value": value}


class FakeClient:
    """Records writes; answers candidate reads from ``existing`` rows [ext_id, name]."""

    def __init__(self, existing: dict[str, list[list[str]]] | None = None) -> None:
        self.existing = existing or {}
        self.reads: list[str] = []
        self.writes: list[tuple[str, dict[str, Any]]] = []

    def query(self, cypher: str, parameters: dict[str, Any] | None = None) -> Any:
        if cypher.startswith("MATCH"):
            self.reads.append(cypher)
            label = cypher.split("(n:")[1].split(")")[0]
            params = parameters or {}
            rows = [r for r in self.existing.get(label, []) if r[1] in params.get("names", [])]
            skip = int(params.get("skip", 0))
            rows = rows[skip : skip + 1024]
            return {"columns": ["n.ext_id", "n.name"], "rows": [[_typed(v) for v in r] for r in rows]}
        self.writes.append((cypher, parameters or {}))
        return {"rows": []}


def test_decode_rows_unwraps_typed_values_and_null() -> None:
    result = {"rows": [[{"type": "string", "value": "a"}, {"type": "null"}, {"type": "integer", "value": 3}]]}
    assert decode_rows(result) == [["a", None, 3]]


def test_load_writes_confirmed_entities_and_relationships() -> None:
    client = FakeClient()
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=client)
    assert res.written == {"entities": 2, "relationships": 1}
    assert res.er_pending == [] and res.dropped_relationships == 0
    assert len(client.writes) == 3


def test_load_dry_run_reads_candidates_but_writes_nothing() -> None:
    client = FakeClient()
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=client, dry_run=True)
    assert client.writes == [] and client.reads
    assert res.written == {"entities": 0, "relationships": 0}
    assert res.planned == {"entities": 2, "relationships": 1}


def test_same_id_keys_in_store_is_not_a_conflict() -> None:
    client = FakeClient({"Person": [["p1", "Ada"]]})
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=client)
    assert res.er_pending == []
    assert res.written["entities"] == 2


def test_same_name_different_id_keys_goes_to_er_pending_and_drops_edges() -> None:
    client = FakeClient({"Person": [["other", "Ada"]]})
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=client)
    assert [p["label"] for p in res.er_pending] == ["Person"]
    assert res.er_pending[0]["reason"] == "identity_ambiguous"
    assert res.written == {"entities": 1, "relationships": 0}
    assert res.dropped_relationships == 1
    got: list[Any] = []
    written = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=client, er_writer=lambda recs: got.extend(recs) or len(recs))
    assert written.er_pending_written == 1
    assert [(r.id, r.label, r.source_id, r.candidate_scores) for r in got] == [
        ("Person:p1", "Person", "s1", [{"matched_id": "Person:other", "outcome": "hard_conflict", "score": None}])
    ]
    assert got[0].write_intent["nodes_upsert"]["row"]["id_keys"] == {"ext_id": "p1"}
    run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=client, er_writer=lambda recs: got.extend(recs) or len(recs), dry_run=True)
    assert len(got) == 1


def test_confirmed_entities_clear_earlier_er_pending() -> None:
    cleared: list[list[str]] = []
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=FakeClient(), er_clear=lambda ids: cleared.append(sorted(ids)) or len(ids))
    assert cleared == [["Organization:o1", "Person:p1"]] and res.er_pending_cleared == 2
    blocked: list[list[str]] = []
    run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=FakeClient({"Person": [["other", "Ada"]]}), er_clear=lambda ids: blocked.append(sorted(ids)) or len(ids))
    assert blocked == [["Organization:o1"]]
    dry: list[list[str]] = []
    run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=FakeClient(), er_clear=lambda ids: dry.append(ids) or 0, dry_run=True)
    assert dry == []


def test_review_decisions_override_er_conflicts_only() -> None:
    conflict = {"Person": [["other", "Ada"]]}
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=FakeClient(conflict), er_decisions={"Person:p1": "Active"})
    assert res.er_pending == [] and res.written == {"entities": 2, "relationships": 1} and res.er_manual_active == 1
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=FakeClient(conflict), er_decisions={"Person:p1": "Rejected"})
    assert res.er_pending == [] and res.written == {"entities": 1, "relationships": 0} and res.er_rejected_skipped == 1
    res = run_hydra_load(DOCS, schema=_schema(), meta=_meta(), client=FakeClient(), er_decisions={"Person:p1": "Rejected"})
    assert res.written == {"entities": 2, "relationships": 1} and res.er_rejected_skipped == 0


def test_empty_input_writes_nothing() -> None:
    client = FakeClient()
    res = run_hydra_load([], schema=_schema(), meta=_meta(), client=client)
    assert res.written == {"entities": 0, "relationships": 0} and client.writes == []


def test_cli_writes_summary_and_er_pending(tmp_path: Path, monkeypatch: Any) -> None:
    ingest = tmp_path / "ingest.jsonl"
    ingest.write_text("\n".join(json.dumps(d, ensure_ascii=False) for d in DOCS) + "\n", encoding="utf-8")
    client = FakeClient({"Person": [["other", "Ada"]]})
    monkeypatch.setattr("pipeline.hydra_load._make_client", lambda args: client)
    rc = main(
        [
            "--ingest", str(ingest),
            "--out-dir", str(tmp_path),
            "--tenant-id", "demo",
            "--catalog", "tenants/demo/stores/hydra/catalog.yaml",
            "--ontology", "tenants/demo/ontology.yaml",
            "--ontology-version", "0.1.0",
            "--run-id", "r1",
        ]
    )
    assert rc == 0
    summary = json.loads((tmp_path / "hydra_load.json").read_text(encoding="utf-8"))
    assert summary["er_pending_count"] == 1
    assert json.loads((tmp_path / "er_pending.json").read_text(encoding="utf-8"))[0]["label"] == "Person"


def test_er_name_match_false_label_is_not_name_conflict_checked() -> None:
    docs = [_node("e1", "Event", "ev1", "독립이사 변경")]
    existing = {"Event": [["ev0", "독립이사 변경"]]}

    blocked = run_hydra_load(docs, schema=_schema(), meta=_meta(), client=FakeClient(existing))
    assert [p["label"] for p in blocked.er_pending] == ["Event"]

    client = FakeClient(existing)
    res = run_hydra_load(docs, schema=_schema({"er_name_match": False}), meta=_meta(), client=client)
    assert res.er_pending == [] and res.written["entities"] == 1
    assert client.reads == []


def test_candidates_chunks_large_name_list() -> None:
    docs = [_node(f"s{i}", "Person", f"p{i}", f"Name{i}") for i in range(1500)]
    seen_chunks: list[int] = []

    class _ChunkCheckClient(FakeClient):
        def query(self, cypher: str, parameters: dict[str, Any] | None = None) -> Any:
            if cypher.startswith("MATCH"):
                seen_chunks.append(len((parameters or {})["names"]))
            return super().query(cypher, parameters)

    client = _ChunkCheckClient()
    res = run_hydra_load(docs, schema=_schema(), meta=_meta(), client=client, dry_run=True)
    assert seen_chunks == [1000, 500]
    assert res.planned["entities"] == 1500


def test_candidates_paginates_when_hydra_caps_return_at_1024() -> None:
    existing_people = [[f"p{i}", "김정호"] for i in range(1200)]
    docs = [_node("s-last", "Person", "p1199", "김정호")]
    client = FakeClient({"Person": existing_people})
    res = run_hydra_load(docs, schema=_schema(), meta=_meta(), client=client, dry_run=True)
    assert res.er_pending == []
    assert res.planned["entities"] == 1
    assert len(client.reads) == 2


def test_er_distinct_by_reads_attr_and_loads_different_person_without_conflict() -> None:
    schema = extract_schema(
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
                    {"name": "birth_ym", "type": "string"},
                ],
                "extract_hints": {"er_distinct_by": ["birth_ym"]},
            }
        ],
        relationships=[],
    )

    def doc(birth: str) -> dict[str, Any]:
        return {"source_id": "s", "text": "", "fields": {"type": "Person", "ext_id": "p1", "name": "Ada", "birth_ym": birth}}

    existing = {"Person": [["other", "Ada", "196212"]]}
    client = FakeClient(existing)
    res = run_hydra_load([doc("196702")], schema=schema, meta=_meta(), client=client)
    assert res.er_pending == [] and res.written["entities"] == 1
    assert "n.birth_ym" in client.reads[0]

    same = run_hydra_load([doc("196212")], schema=schema, meta=_meta(), client=FakeClient(existing))
    assert [p["label"] for p in same.er_pending] == ["Person"]


def test_task_llm_rows_load_and_review_goes_pending() -> None:
    from pipeline.types import ExtractedEntity, ExtractedRelationship, ExtractPayload

    class FakeTask:
        def extract_task(self, *, text, task, schema):
            return ExtractPayload(
                entities=[ExtractedEntity("Organization", {"ext_id": "샘플", "name": "샘플"})],
                relationships=[ExtractedRelationship("WORKS_AT", "Person", {"ext_id": "p1"}, "Organization", {"ext_id": "샘플"})],
                review=[{"raw_type": "WORKS_AT", "payload": {"item": {"name": "없음"}, "text": text}}],
            )

    task = {"relationship": "WORKS_AT", "from_type": "Person", "from_keys": {"ext_id": "p1"}, "to_type": "Organization", "fill": [], "set": {}}
    docs = [_node("s1", "Person", "p1", "홍길동"), {"source_id": "s2", "text": "샘플 이사", "fields": {"_llm": task}}]
    skipped = run_hydra_load(docs, schema=_schema(), meta=_meta(), client=FakeClient())
    assert skipped.written == {"entities": 1, "relationships": 0}
    res = run_hydra_load(docs, schema=_schema(), meta=_meta(), client=FakeClient(), task_llm=FakeTask())
    assert res.written == {"entities": 2, "relationships": 1}
    assert res.pending_count == 1 and [p.reason for p in res.pending] == ["evidence_review"]
    client = FakeClient()
    written = run_hydra_load(docs, schema=_schema(), meta=_meta(), client=client, task_llm=FakeTask(), pending_review_template="-- pending")
    assert written.pending_written == 1
    assert [len(p["rows"]) for c, p in client.writes if c == "-- pending"] == [1]
    dry = FakeClient()
    run_hydra_load(docs, schema=_schema(), meta=_meta(), client=dry, task_llm=FakeTask(), pending_review_template="-- pending", dry_run=True)
    assert dry.writes == []
