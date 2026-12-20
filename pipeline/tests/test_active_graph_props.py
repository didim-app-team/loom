"""M7: Active Hydra nodes record id_keys + load props as graph properties.

MCP exact/bind reads graph attributes — keys must not live only in loom.nodes.
"""

from __future__ import annotations

from typing import Any

import pytest

from compiler.artifacts import extract_schema, hydra_load_templates
from compiler.id_keys import entity_physical_id, node_merge_template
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
    """Cypher must SET id_keys onto the node — MERGE by physical id alone is not enough for MCP."""
    cypher = node_merge_template("Person", ["ext_id", "name"])
    assert "SET n:Person, n.store_id = row.store_id, n.ext_id = row.ext_id, n.name = row.name" in cypher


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
    batch = plan.entity_batches["Person"]
    row = batch.params["rows"][0]
    assert row == {
        "id": entity_physical_id("hydra", "Person", ["ext_id"], {"ext_id": "corp:이름:생년"}),
        "store_id": "hydra",
        "ext_id": "corp:이름:생년",
        "name": "Ada",
    }
    assert "extra_meta" not in row
    assert "n.ext_id = row.ext_id, n.name = row.name" in batch.cypher


def test_plan_active_merge_groups_rows_by_property_signature() -> None:
    schema = _schema()
    with_name = confirm_manual(
        {"type": "Person", "properties": {"ext_id": "p-1", "name": "Ada"}}, schema=schema
    )
    without_name = confirm_manual(
        {"type": "Person", "properties": {"ext_id": "p-2"}}, schema=schema
    )
    plan = plan_active_merge(
        [with_name, without_name],
        relationships=[],
        templates=_templates(schema),
        schema=schema,
        meta=_meta(),
    )
    assert sorted(plan.entity_batches) == ["Person#1", "Person#2"]
    by_sig = {tuple(sorted(r)): b for b in plan.entity_batches.values() for r in b.params["rows"][:1]}
    assert "n.name = row.name" in by_sig[("ext_id", "id", "name", "store_id")].cypher
    assert "n.name" not in by_sig[("ext_id", "id", "store_id")].cypher


def test_plan_active_merge_coalesces_duplicate_physical_id_rows() -> None:
    schema = _schema()
    sparse = confirm_manual({"type": "Person", "properties": {"ext_id": "p-1"}}, schema=schema)
    rich = confirm_manual(
        {"type": "Person", "properties": {"ext_id": "p-1", "name": "Ada"}}, schema=schema
    )
    plan = plan_active_merge(
        [sparse, rich],
        relationships=[],
        templates=_templates(schema),
        schema=schema,
        meta=_meta(),
    )
    assert list(plan.entity_batches) == ["Person"]
    rows = plan.entity_batches["Person"].params["rows"]
    assert len(rows) == 1 and rows[0]["name"] == "Ada"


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
