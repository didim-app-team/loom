"""TDD tests for OllamaEmbedder, upsert_active_index, and Hydra -> loom.nodes Active sync."""

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

import pytest

from pipeline.embed import EMBED_DIM, EMBED_MODEL_KEY, EmbedDimensionError, OllamaEmbedder, embed_texts
from pipeline.loom_index import IndexRecord, sync_hydra_active_index
from pipeline.loom_pg import fetch_indexed_active_ids, upsert_active_index
from pipeline.types import BatchMeta


def test_ollama_embedder_single_and_batch_and_dim_validation() -> None:
    calls: list[dict[str, Any]] = []

    def fake_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        body = json.loads(data.decode())
        calls.append({"url": url, "body": body})
        inp = body["input"]
        items = inp if isinstance(inp, list) else [inp]
        vecs = [[0.125] * EMBED_DIM for _ in items]
        return 200, json.dumps({"embeddings": vecs}).encode()

    emb = OllamaEmbedder("http://ollama:11434", model=EMBED_MODEL_KEY, post=fake_post)
    single = emb.embed("삼성전자")
    assert len(single) == EMBED_DIM
    batch = embed_texts(["삼성전자", "SK하이닉스", "현대자동차"], embedder=emb, batch_size=2)
    assert len(batch) == 3
    assert len(calls) == 3  # 1 single + 2 batches (size 2 + size 1)
    assert calls[1]["body"]["input"] == ["삼성전자", "SK하이닉스"]

    def bad_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        return 200, json.dumps({"embeddings": [[0.1, 0.2]]}).encode()

    bad = OllamaEmbedder("http://ollama:11434", post=bad_post)
    with pytest.raises(EmbedDimensionError):
        bad.embed("oops")

    # Bisect fallback when a multi-item batch hits runner batch overflow (HTTP 400)
    def overflow_above_one(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        inp = json.loads(data.decode())["input"]
        items = inp if isinstance(inp, list) else [inp]
        if len(items) > 1:
            return 400, b'{"error":"batch too large"}'
        return 200, json.dumps({"embeddings": [[0.5] * EMBED_DIM]}).encode()

    bisect_emb = OllamaEmbedder("http://ollama:11434", post=overflow_above_one)
    vecs = bisect_emb.embed_many(["a", "b", "c"])
    assert len(vecs) == 3
    assert all(len(v) == EMBED_DIM for v in vecs)


def test_upsert_active_index_clears_er_pending_and_preserves_review_run_id() -> None:
    executed: list[tuple[str, tuple[Any, ...]]] = []

    class FakeConn:
        def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
            executed.append((sql, tuple(params)))

            class _Cur:
                def fetchall(self) -> list[tuple[Any, ...]]:
                    return [("Organization:00126380",)]

            return _Cur()

        def commit(self) -> None:
            return None

    rec = IndexRecord(
        id="Organization:00126380",
        label="Organization",
        store_id="hydra",
        status="Active",
        context_text="Organization ext_id=00126380 name=삼성전자",
        embedding=[0.0] * EMBED_DIM,
        embed_model_key=EMBED_MODEL_KEY,
        source_version="sv-1",
        run_id="sync-1",
        ontology_version="0.4.1",
        name="삼성전자",
        updated_at="2026-12-23T00:00:00Z",
        write_intent={
            "storage": "loom_index",
            "nodes_upsert": {
                "table": "loom.nodes",
                "row": {"id_keys": {"ext_id": "00126380"}},
            },
        },
    )
    conn = FakeConn()
    n = upsert_active_index(conn, [rec])
    assert n == 1
    sql_joined = "\n".join(s for s, _ in executed)
    assert "DELETE FROM loom.er_pending" in sql_joined
    assert "INSERT INTO loom.nodes" in sql_joined
    assert "::public.halfvec(768)" in sql_joined
    assert "LIKE 'review:%%'" in sql_joined

    indexed = fetch_indexed_active_ids(conn, "hydra")
    assert indexed == {"Organization:00126380"}


def test_sync_hydra_active_index_skips_already_indexed_and_batches() -> None:
    schema = {
        "entities": {
            "Organization": {
                "id_keys": ["ext_id"],
                "properties": {"ext_id": "string", "name": "string"},
            },
            "BusinessGroup": {
                "id_keys": ["group_name"],
                "properties": {"group_name": "string", "name": "string"},
            },
        },
        "relationships": {},
    }

    class FakeHydra:
        def query(self, cypher: str, parameters: Mapping[str, Any] | None = None) -> Any:
            if ":Organization" in cypher:
                if (parameters or {}).get("skip", 0) > 0:
                    return {"columns": ["ext_id", "name"], "rows": []}
                return {
                    "columns": ["ext_id", "name"],
                    "rows": [
                        [{"type": "string", "value": "00126380"}, {"type": "string", "value": "삼성전자"}],
                        [{"type": "string", "value": "00164779"}, {"type": "string", "value": "SK하이닉스"}],
                    ],
                }
            if ":BusinessGroup" in cypher:
                return {
                    "columns": ["group_name", "name"],
                    "rows": [[{"type": "string", "value": "삼성"}, {"type": "string", "value": "삼성"}]],
                }
            return {"columns": [], "rows": []}

    upserted: list[IndexRecord] = []

    class FakeConn:
        def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
            if "SELECT id FROM loom.nodes" in sql:

                class _Cur:
                    def fetchall(self) -> list[tuple[str]]:
                        return [("Organization:00126380",)]

                return _Cur()
            if "INSERT INTO loom.nodes" in sql:
                # Track via params[1] = id
                pass

            class _Empty:
                def fetchall(self) -> list[Any]:
                    return []

            return _Empty()

        def commit(self) -> None:
            return None

    class FakeBatchEmbedder:
        def embed(self, text: str) -> list[float]:
            return [0.25] * EMBED_DIM

        def embed_many(self, texts: Sequence[str]) -> list[list[float]]:
            return [[0.25] * EMBED_DIM for _ in texts]

    meta = BatchMeta(
        run_id="sync-run",
        store_id="hydra",
        ontology_version="0.4.1",
        backend="hydra",
        source_version="hydra-live",
        started_at="2026-12-23T00:00:00Z",
        tenant_id="dart",
    )
    stats = sync_hydra_active_index(
        client=FakeHydra(),
        conn=FakeConn(),
        schema=schema,
        meta=meta,
        embedder=FakeBatchEmbedder(),
        labels=["Organization", "BusinessGroup"],
        batch_size=2,
        record_sink=upserted.extend,
    )
    # 00126380 was already indexed -> skipped; 00164779 + 삼성 = 2 indexed!
    assert stats["skipped"] == 1
    assert stats["indexed"] == 2
    assert {r.id for r in upserted} == {"Organization:00164779", "BusinessGroup:삼성"}
