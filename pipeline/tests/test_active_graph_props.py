"""M7: Active Hydra nodes record id_keys + load props as graph properties.

MCP exact/bind reads graph attributes — keys must not live only in loom.nodes.
"""

from __future__ import annotations

from typing import Any

import pytest

from compiler.artifacts import extract_schema, hydra_load_templates
from compiler.id_keys import node_merge_template
from pipeline.active import (
    ActiveLoadError,
    ConfirmedActive,
    confirm_manual,
    plan_active_merge,
)
from pipeline.loom_index import entity_graph_props, entity_id_keys_map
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


def _templates(schema: dict[str, Any]) -> dict[str, Any]:
    return hydra_load_templates(
        ontology_version=schema["ontology_version"],
        store_id=schema["store_id"],
        tenant_id=schema.get("tenant_id"),
        entities=schema["entities"],
        relationships={},
    )


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-graph-props",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="src-v1",
        started_at="2026-12-18T00:00:00Z",
        tenant_id="demo",
    )


def test_node_merge_template_sets_keys_and_properties_on_graph() -> None:
    """Cypher must SET id_keys onto the node — MERGE match alone is not enough for MCP."""
    cypher = node_merge_template("Person", ["ext_id"])
    assert "SET n += row.keys, n += row.properties, n.store_id = $store_id" in cypher


def test_entity_graph_props_projects_id_keys_and_declared_load_props() -> None:
    schema = _schema()
    props = entity_graph_props(
        "Person",
        {"ext_id": "p-1", "name": "Ada", "noise": "drop-me"},
        schema=schema,
    )
    assert props == {"ext_id": "p-1", "name": "Ada"}
    assert "noise" not in props
    assert entity_id_keys_map("Person", props, schema=schema) == {"ext_id": "p-1"}


def test_entity_graph_props_composite_id_keys_and_optional_name() -> None:
    schema = _schema(composite=True)
    props = entity_graph_props(
        "Person",
        {"org_code": "001", "code": "A", "name": "Ada"},
        schema=schema,
    )
    assert props == {"code": "A", "name": "Ada", "org_code": "001"}
    assert list(entity_id_keys_map("Person", props, schema=schema).keys()) == [
        "org_code",
        "code",
    ]


def test_entity_graph_props_requires_id_keys() -> None:
    schema = _schema()
    with pytest.raises(ValueError, match="id_keys"):
        entity_graph_props("Person", {"name": "Ada"}, schema=schema)


def test_plan_active_merge_row_carries_keys_and_graph_load_props() -> None:
    schema = _schema()
    confirmed = confirm_manual(
        {
            "type": "Person",
            "properties": {
                "ext_id": "corp:이름:생년",
                "name": "Ada",
                "extra_meta": "not-on-graph",
            },
            "store_id": "hydra",
            "source_id": "d1",
        },
        schema=schema,
    )
    plan = plan_active_merge(
        [confirmed],
        relationships=[],
        templates=_templates(schema),
        schema=schema,
        meta=_meta(),
    )
    row = plan.entity_batches["Person"].params["rows"][0]
    assert row["keys"] == {"ext_id": "corp:이름:생년"}
    assert row["properties"] == {"ext_id": "corp:이름:생년", "name": "Ada"}
    assert "extra_meta" not in row["properties"]
    # Effective graph attrs after SET n += keys, n += properties, n.store_id
    graph = {**row["keys"], **row["properties"], "store_id": "hydra"}
    assert graph["ext_id"] == "corp:이름:생년"
    assert graph["name"] == "Ada"
    assert graph["store_id"] == "hydra"
    assert "SET n += row.keys, n += row.properties" in plan.entity_batches["Person"].cypher


def test_plan_active_merge_rejects_missing_id_keys_for_graph() -> None:
    schema = _schema()
    # Bypass confirm_* (which also requires keys) to assert MERGE row build fails.
    bogus = ConfirmedActive(
        entity={
            "type": "Person",
            "properties": {"name": "NoKey"},
            "store_id": "hydra",
        },
        promotion="manual",
        allow_hydra_merge=True,
        entity_id="Person:broken",
    )
    with pytest.raises(ActiveLoadError, match="id_keys"):
        plan_active_merge(
            [bogus],
            relationships=[],
            templates=_templates(schema),
            schema=schema,
            meta=_meta(),
        )
