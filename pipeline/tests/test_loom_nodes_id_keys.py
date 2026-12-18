"""M7: loom.nodes.id_keys (jsonb) is the MCP search_entities.keys source."""

from __future__ import annotations

from typing import Any, Sequence

import pytest

from compiler.artifacts import extract_schema
from pipeline.loom_index import (
    entity_id_keys_map,
    entity_stable_id,
    index_entities_with_embeddings,
)
from pipeline.types import BatchMeta


def _schema(*, composite: bool = False) -> dict[str, Any]:
    person_keys = ["org_code", "code"] if composite else ["ext_id"]
    person_props = (
        [
            {"name": "org_code", "type": "string", "required": True},
            {"name": "code", "type": "string", "required": True},
            {"name": "name", "type": "string"},
        ]
        if composite
        else [
            {"name": "ext_id", "type": "string", "required": True},
            {"name": "name", "type": "string"},
        ]
    )
    return extract_schema(
        ontology_version="0.1.0",
        store_id="hydra",
        tenant_id="demo",
        entities=[
            {
                "name": "Person",
                "id_keys": person_keys,
                "properties": person_props,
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
        relationships=[],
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
    def embed(self, text: str) -> Sequence[float]:
        return [0.1] * 768


def test_entity_id_keys_map_single_and_composite() -> None:
    schema = _schema()
    assert entity_id_keys_map(
        "Person",
        {"ext_id": "p-1", "name": "Ada"},
        schema=schema,
    ) == {"ext_id": "p-1"}

    composite = _schema(composite=True)
    assert entity_id_keys_map(
        "Person",
        {"org_code": "001", "code": "A", "name": "Ada"},
        schema=composite,
    ) == {"org_code": "001", "code": "A"}


def test_entity_id_keys_map_rejects_missing_or_empty() -> None:
    schema = _schema()
    with pytest.raises(ValueError, match="id_keys"):
        entity_id_keys_map("Person", {"name": "Ada"}, schema=schema)
    with pytest.raises(ValueError, match="id_keys"):
        entity_id_keys_map("Person", {"ext_id": ""}, schema=schema)


def test_loom_nodes_upsert_includes_id_keys_jsonb_map() -> None:
    """Index upsert row must carry id_keys map — never rely on parsing ``id``."""
    person = {
        "type": "Person",
        "properties": {"ext_id": "corp:이름:생년", "name": "Ada"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    records = index_entities_with_embeddings(
        [person],
        relationships=[],
        schema=_schema(),
        meta=_meta(),
        embedder=_FakeEmbedder(),
        status="Active",
    )
    row = records[0].write_intent["nodes_upsert"]["row"]
    assert row["id"] == entity_stable_id(
        "Person", person["properties"], schema=_schema()
    )
    assert ":" in row["id"]  # colon in key value must not be join source
    assert row["id_keys"] == {"ext_id": "corp:이름:생년"}
    assert "name" not in row["id_keys"]


def test_composite_id_keys_preserve_declaration_order() -> None:
    person = {
        "type": "Person",
        "properties": {"org_code": "001", "code": "A", "name": "Ada"},
        "store_id": "hydra",
        "source_id": "d1",
    }
    records = index_entities_with_embeddings(
        [person],
        relationships=[],
        schema=_schema(composite=True),
        meta=_meta(),
        embedder=_FakeEmbedder(),
        status="Active",
    )
    keys = records[0].write_intent["nodes_upsert"]["row"]["id_keys"]
    assert list(keys.keys()) == ["org_code", "code"]
    assert keys == {"org_code": "001", "code": "A"}
