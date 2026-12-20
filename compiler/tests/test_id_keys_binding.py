"""Hydra 정수 id 어댑터: 물리 id · 노드/엣지 MERGE 템플릿 (compiler/DESIGN.md § hydra_load_templates)."""

from __future__ import annotations

import pytest

from compiler.id_keys import (
    entity_physical_id,
    node_merge_template,
    physical_id,
    relationship_merge_template,
    relationship_physical_id,
)


def test_physical_id_is_deterministic_non_negative_int63() -> None:
    a = physical_id("hydra", "Person", "00138792:홍길동:195109")
    assert a == physical_id("hydra", "Person", "00138792:홍길동:195109")
    assert isinstance(a, int) and 0 <= a < 2**63


def test_physical_id_separates_parts_and_inputs() -> None:
    assert physical_id("a", "bc") != physical_id("ab", "c")
    assert physical_id("hydra", "Person", "x") != physical_id("puppy", "Person", "x")
    assert physical_id("hydra", "Person", "x") != physical_id("hydra", "Organization", "x")


def test_entity_physical_id_uses_id_key_order() -> None:
    keys = {"code": "A", "org_code": "001"}
    one = entity_physical_id("hydra", "Sku", ["org_code", "code"], keys)
    assert one == physical_id("hydra", "Sku", "001", "A")
    assert one != entity_physical_id("hydra", "Sku", ["code", "org_code"], keys)


def test_entity_physical_id_requires_every_key() -> None:
    with pytest.raises(ValueError, match="code"):
        entity_physical_id("hydra", "Sku", ["org_code", "code"], {"org_code": "001"})
    with pytest.raises(ValueError, match="id_keys"):
        entity_physical_id("hydra", "Sku", [], {})


def test_relationship_physical_id_depends_on_type_and_endpoints() -> None:
    base = relationship_physical_id("hydra", "OFFICER_OF", 1, 2)
    assert base == relationship_physical_id("hydra", "OFFICER_OF", 1, 2)
    assert base != relationship_physical_id("hydra", "OFFICER_OF", 2, 1)
    assert base != relationship_physical_id("hydra", "OTHER", 1, 2)


def test_node_merge_template_sets_label_first_then_properties() -> None:
    cypher = node_merge_template("Person", ["ext_id", "name"])
    assert cypher == (
        "UNWIND $rows AS row\n"
        "MERGE (n {id: row.id})\n"
        "SET n:Person, n.store_id = row.store_id, n.ext_id = row.ext_id, n.name = row.name"
    )


def test_node_merge_template_composite_keys_and_dedup_store_id() -> None:
    cypher = node_merge_template("Sku", ["org_code", "code", "store_id"])
    assert "n.org_code = row.org_code, n.code = row.code" in cypher
    assert cypher.count("n.store_id") == 1


def test_node_merge_template_rejects_empty_props() -> None:
    with pytest.raises(ValueError, match="props"):
        node_merge_template("Person", [])


def test_relationship_merge_template_matches_labelled_endpoints_by_id() -> None:
    cypher = relationship_merge_template(
        "OFFICER_OF", from_label="Person", to_label="Organization", props=["position"]
    )
    assert cypher == (
        "UNWIND $rows AS row\n"
        "MATCH (a:Person {id: row.from_id}), (b:Organization {id: row.to_id})\n"
        "MERGE (a)-[r:OFFICER_OF {id: row.id}]->(b)\n"
        "SET r.store_id = row.store_id, r.position = row.position"
    )


def test_relationship_merge_template_without_props_still_sets_store_id() -> None:
    cypher = relationship_merge_template("DISCLOSES", from_label="Filing", to_label="CorporateEvent", props=[])
    assert cypher.endswith("SET r.store_id = row.store_id")
