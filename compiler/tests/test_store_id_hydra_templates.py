"""Hydra MERGE templates bind ``store_id`` (ARCHITECTURE §1.11 · M6)."""

from __future__ import annotations

import pytest

from compiler.artifacts import hydra_load_templates, mcp_tool_descriptors
from compiler.id_keys import pending_review_merge_template, relationship_merge_template


def test_relationship_merge_template_sets_edge_store_id() -> None:
    cypher = relationship_merge_template(
        "WORKS_AT", from_label="Person", to_label="Organization", props=[]
    )
    assert "SET r.store_id = row.store_id" in cypher
    assert "tenant_id" not in cypher


def test_pending_review_merge_template_binds_store_id() -> None:
    cypher = pending_review_merge_template()
    assert cypher == (
        "UNWIND $rows AS row\n"
        "MERGE (p {id: row.id})\n"
        "SET p:PendingReview, p.store_id = row.store_id, p.fingerprint = row.fingerprint, p.reason = row.reason, "
        "p.raw_type = row.raw_type, p.payload = row.payload, p.source_id = row.source_id, p.run_id = row.run_id, "
        "p.ontology_version = row.ontology_version, p.created_at = row.created_at"
    )


def test_hydra_load_templates_carry_store_id_in_rows() -> None:
    out = hydra_load_templates(
        ontology_version="0.1.0",
        store_id="hydra",
        tenant_id="demo",
        entities={"Person": {"id_keys": ["ext_id"], "properties": ["ext_id", "name"]}},
        relationships={
            "WORKS_AT": {
                "from": "Person",
                "to": "Organization",
                "from_id_keys": ["ext_id"],
                "to_id_keys": ["ext_id"],
                "properties": ["since"],
            }
        },
    )
    assert out["store_id"] == "hydra"
    assert out["tenant_id"] == "demo"  # optional meta on artifact root
    person = out["templates"]["entities"]["Person"]
    assert "n.store_id = row.store_id" in person
    assert "n.ext_id = row.ext_id" in person
    assert "tenant_id" not in person
    works = out["templates"]["relationships"]["WORKS_AT"]
    assert "r.store_id = row.store_id" in works
    assert out["templates"]["pending_review"] == pending_review_merge_template()


def test_mcp_tool_descriptors_tenant_unit_has_stores_not_backend() -> None:
    out = mcp_tool_descriptors(
        ontology_version="0.1.0",
        tenant_id="demo",
        stores=[
            {
                "store_id": "hydra",
                "backend": "hydra",
                "hosts": {"entities": ["Person"], "relationships": []},
            }
        ],
        allowed_entity_types=["Person", "Organization"],
        allowed_relationship_types=["WORKS_AT"],
        entities={},
        relationships={},
    )
    assert out["tenant_id"] == "demo"
    assert "backend" not in out
    assert out["stores"][0]["store_id"] == "hydra"


def test_mcp_tool_descriptors_rejects_empty_tenant_id() -> None:
    with pytest.raises(ValueError, match="tenant_id"):
        mcp_tool_descriptors(
            ontology_version="0.1.0",
            tenant_id="",
            stores=[],
            allowed_entity_types=["Person"],
            allowed_relationship_types=[],
            entities={},
            relationships={},
        )
