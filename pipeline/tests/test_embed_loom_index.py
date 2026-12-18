"""M2: node text + 1-hop relationship text → embed → Postgres loom derived index."""

from __future__ import annotations

from typing import Any, Sequence

import pytest

from compiler.artifacts import extract_schema
from pipeline.embed import EMBED_DIM, EMBED_MODEL_KEY, EmbedDimensionError, embed_text
from pipeline.loom_index import (
    IndexRecord,
    build_context_text,
    entity_stable_id,
    index_entities_with_embeddings,
)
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


class _FakeEmbedder:
    """Deterministic 768-d stub (no live Ollama)."""

    def __init__(self, dim: int = EMBED_DIM) -> None:
        self.dim = dim
        self.calls: list[str] = []

    def embed(self, text: str) -> Sequence[float]:
        self.calls.append(text)
        seed = sum(ord(c) for c in text) % 97
        return [((seed + i) % 97) / 97.0 for i in range(self.dim)]


def test_entity_stable_id_from_id_keys() -> None:
    schema = _schema()
    eid = entity_stable_id(
        "Person",
        {"ext_id": "p-1", "name": "Ada"},
        schema=schema,
    )
    assert eid == "Person:p-1"


def test_context_text_includes_node_and_1hop_relationship() -> None:
    person = {
        "type": "Person",
        "properties": {"ext_id": "p-1", "name": "Ada"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    org = {
        "type": "Organization",
        "properties": {"ext_id": "o-1", "name": "Acme"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    rel = {
        "type": "WORKS_AT",
        "from_type": "Person",
        "from_keys": {"ext_id": "p-1"},
        "to_type": "Organization",
        "to_keys": {"ext_id": "o-1"},
        "properties": {},
        "store_id": "hydra",
        "source_id": "d1",
    }
    text = build_context_text(
        person,
        relationships=[rel],
        entities=[person, org],
        schema=_schema(),
    )
    assert "Person" in text
    assert "Ada" in text
    assert "ext_id=p-1" in text
    assert "WORKS_AT" in text
    assert "Organization" in text
    assert "Acme" in text


def test_context_text_omits_unrelated_hops() -> None:
    person = {
        "type": "Person",
        "properties": {"ext_id": "p-1", "name": "Ada"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    other = {
        "type": "Person",
        "properties": {"ext_id": "p-2", "name": "Bob"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    org = {
        "type": "Organization",
        "properties": {"ext_id": "o-1", "name": "Acme"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    rel_other = {
        "type": "WORKS_AT",
        "from_type": "Person",
        "from_keys": {"ext_id": "p-2"},
        "to_type": "Organization",
        "to_keys": {"ext_id": "o-1"},
        "properties": {},
        "store_id": "hydra",
        "source_id": "d1",
    }
    text = build_context_text(
        person,
        relationships=[rel_other],
        entities=[person, other, org],
        schema=_schema(),
    )
    assert "Ada" in text
    assert "WORKS_AT" not in text
    assert "Bob" not in text


def test_embed_text_requires_768_dims() -> None:
    class Bad:
        def embed(self, text: str) -> Sequence[float]:
            return [0.1, 0.2]

    with pytest.raises(EmbedDimensionError, match="768"):
        embed_text("hello", embedder=Bad())


def test_index_entities_writes_loom_nodes_upsert_with_embedding() -> None:
    person = {
        "type": "Person",
        "properties": {"ext_id": "p-1", "name": "Ada"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    org = {
        "type": "Organization",
        "properties": {"ext_id": "o-1", "name": "Acme"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    rel = {
        "type": "WORKS_AT",
        "from_type": "Person",
        "from_keys": {"ext_id": "p-1"},
        "to_type": "Organization",
        "to_keys": {"ext_id": "o-1"},
        "properties": {},
        "store_id": "hydra",
        "source_id": "d1",
    }
    embedder = _FakeEmbedder()
    records = index_entities_with_embeddings(
        [person, org],
        relationships=[rel],
        schema=_schema(),
        meta=_meta(),
        embedder=embedder,
        status="Active",
    )
    assert len(records) == 2
    assert all(isinstance(r, IndexRecord) for r in records)
    assert len(embedder.calls) == 2

    by_id = {r.id: r for r in records}
    person_rec = by_id["Person:p-1"]
    assert person_rec.status == "Active"
    assert person_rec.embed_model_key == EMBED_MODEL_KEY
    assert len(person_rec.embedding) == EMBED_DIM
    assert "WORKS_AT" in person_rec.context_text
    assert person_rec.write_intent["storage"] == "loom_index"
    assert person_rec.write_intent["nodes_upsert"]["table"] == "loom.nodes"
    row = person_rec.write_intent["nodes_upsert"]["row"]
    assert row["embedding"] == person_rec.embedding
    assert row["context_text"] == person_rec.context_text
    assert row["embed_model_key"] == EMBED_MODEL_KEY
    assert row["source_version"] == "src-v1"
    assert row["status"] == "Active"
    assert row["id_keys"] == {"ext_id": "p-1"}
    assert "cypher" not in person_rec.write_intent

    org_rec = by_id["Organization:o-1"]
    assert "WORKS_AT" in org_rec.context_text
    assert "Ada" in org_rec.context_text


def test_index_entities_rejects_non_hydra_backend() -> None:
    meta = BatchMeta(
        run_id="run-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="puppy",
        source_version="src-v1",
        started_at="2026-12-15T00:00:00Z",
        tenant_id="demo",
    )
    with pytest.raises(ValueError, match="hydra"):
        index_entities_with_embeddings(
            [],
            relationships=[],
            schema=_schema(),
            meta=meta,
            embedder=_FakeEmbedder(),
        )
