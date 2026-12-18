"""M2: 이웃 1홉 변경 시 재임베딩; Puppy 경로에 ER/벡터 없음."""

from __future__ import annotations

from typing import Any, Sequence

import pytest

from compiler.artifacts import extract_schema
from pipeline.embed import EMBED_DIM
from pipeline.er import ActiveCandidate, resolve_entity
from pipeline.loom_index import (
    collect_reembed_ids,
    index_entities_with_embeddings,
    reembed_affected_entities,
)
from pipeline.puppy_path import PuppyErVectorForbidden, assert_puppy_no_er_vector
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


def _hydra_meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="src-v2",
        started_at="2026-12-15T00:00:00Z",
        tenant_id="demo",
    )


def _puppy_meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="puppy",
        source_version="src-v1",
        started_at="2026-12-15T00:00:00Z",
        tenant_id="demo",
    )


class _FakeEmbedder:
    def __init__(self, dim: int = EMBED_DIM) -> None:
        self.dim = dim
        self.calls: list[str] = []

    def embed(self, text: str) -> Sequence[float]:
        self.calls.append(text)
        seed = sum(ord(c) for c in text) % 97
        return [((seed + i) % 97) / 97.0 for i in range(self.dim)]


def _graph() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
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
    return [person, other, org], [rel]


def test_collect_reembed_ids_includes_changed_and_1hop_neighbors() -> None:
    entities, rels = _graph()
    targets = collect_reembed_ids(
        changed_entity_ids={"Organization:o-1"},
        entities=entities,
        relationships=rels,
        schema=_schema(),
    )
    assert targets == {"Organization:o-1", "Person:p-1"}


def test_collect_reembed_ids_relationship_endpoints() -> None:
    entities, rels = _graph()
    targets = collect_reembed_ids(
        changed_entity_ids=set(),
        changed_relationships=rels,
        entities=entities,
        relationships=rels,
        schema=_schema(),
    )
    assert targets == {"Person:p-1", "Organization:o-1"}


def test_reembed_affected_only_indexes_targets_with_full_1hop_context() -> None:
    entities, rels = _graph()
    # Neighbor org rename → Person context must refresh with new org name.
    entities[2] = {
        "type": "Organization",
        "properties": {"ext_id": "o-1", "name": "Acme Renamed"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    embedder = _FakeEmbedder()
    records = reembed_affected_entities(
        entities,
        relationships=rels,
        schema=_schema(),
        meta=_hydra_meta(),
        embedder=embedder,
        changed_entity_ids={"Organization:o-1"},
        status="Active",
        updated_at="2026-12-15T12:00:00Z",
    )
    by_id = {r.id: r for r in records}
    assert set(by_id) == {"Organization:o-1", "Person:p-1"}
    assert "Person:p-2" not in by_id
    assert "Acme Renamed" in by_id["Person:p-1"].context_text
    assert "WORKS_AT" in by_id["Person:p-1"].context_text
    assert len(embedder.calls) == 2


def test_reembed_rejects_puppy_backend() -> None:
    entities, rels = _graph()
    with pytest.raises(ValueError, match="hydra"):
        reembed_affected_entities(
            entities,
            relationships=rels,
            schema=_schema(),
            meta=_puppy_meta(),
            embedder=_FakeEmbedder(),
            changed_entity_ids={"Person:p-1"},
        )


def test_index_and_assert_puppy_forbids_er_vector() -> None:
    assert_puppy_no_er_vector(_puppy_meta())
    with pytest.raises(PuppyErVectorForbidden, match="ER|vector|임베딩"):
        assert_puppy_no_er_vector(_hydra_meta())

    with pytest.raises(ValueError, match="hydra"):
        index_entities_with_embeddings(
            [],
            relationships=[],
            schema=_schema(),
            meta=_puppy_meta(),
            embedder=_FakeEmbedder(),
        )

    # ER resolve is pure; puppy Stage1 must not feed embeddings into it via index path.
    decision = resolve_entity(
        {"type": "Person", "properties": {"ext_id": "p-1", "name": "Ada"}},
        [
            ActiveCandidate(
                id="Person:p-1",
                label="Person",
                properties={"ext_id": "p-1", "name": "Ada"},
            )
        ],
        schema=_schema(),
    )
    assert decision.outcome == "active_merge"
