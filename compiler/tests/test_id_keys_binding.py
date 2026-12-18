"""임의/복합 id_keys → Cypher 파라미터 바인딩 일반화 (compiler/DESIGN.md § hydra_load_templates)."""

from __future__ import annotations

import pytest

from compiler.id_keys import (
    merge_map_props,
    node_merge_template,
    relationship_merge_template,
)


def test_merge_map_props_single_key() -> None:
    assert merge_map_props(["ext_id"]) == (
        "store_id: $store_id, ext_id: row.keys.ext_id"
    )


def test_merge_map_props_composite_keys_preserve_order() -> None:
    assert merge_map_props(["org_code", "code"]) == (
        "store_id: $store_id, org_code: row.keys.org_code, code: row.keys.code"
    )


def test_merge_map_props_custom_keys_path() -> None:
    assert merge_map_props(["ext_id"], keys_path="row.from_keys") == (
        "store_id: $store_id, ext_id: row.from_keys.ext_id"
    )


def test_merge_map_props_rejects_empty_id_keys() -> None:
    with pytest.raises(ValueError, match="id_keys"):
        merge_map_props([])


def test_node_merge_template_single_key() -> None:
    cypher = node_merge_template("Person", ["ext_id"])
    assert cypher == (
        "UNWIND $rows AS row\n"
        "MERGE (n:Person {store_id: $store_id, ext_id: row.keys.ext_id})\n"
        "SET n += row.keys, n += row.properties, n.store_id = $store_id"
    )


def test_node_merge_template_composite_keys() -> None:
    cypher = node_merge_template("Sku", ["org_code", "code"])
    assert "org_code: row.keys.org_code" in cypher
    assert "code: row.keys.code" in cypher
    assert cypher.startswith("UNWIND $rows AS row\nMERGE (n:Sku {")


def test_relationship_merge_template_binds_from_and_to_keys() -> None:
    cypher = relationship_merge_template(
        "WORKS_AT",
        from_label="Person",
        to_label="Organization",
        from_id_keys=["ext_id"],
        to_id_keys=["ext_id"],
    )
    assert "MATCH (a:Person {store_id: $store_id, ext_id: row.from_keys.ext_id})" in cypher
    assert (
        "MATCH (b:Organization {store_id: $store_id, ext_id: row.to_keys.ext_id})"
        in cypher
    )
    assert "MERGE (a)-[r:WORKS_AT]->(b)" in cypher


def test_relationship_merge_template_composite_endpoint_keys() -> None:
    cypher = relationship_merge_template(
        "CONTAINS",
        from_label="Org",
        to_label="Sku",
        from_id_keys=["org_code"],
        to_id_keys=["org_code", "code"],
    )
    assert "row.from_keys.org_code" in cypher
    assert "row.to_keys.org_code" in cypher
    assert "row.to_keys.code" in cypher
