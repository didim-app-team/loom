"""tenant_id in hydra templates + mcp descriptors (ARCHITECTURE §1.11 · §4)."""

from __future__ import annotations

import pytest

from compiler.artifacts import artifact_root, hydra_load_templates, mcp_tool_descriptors
from compiler.id_keys import pending_review_merge_template, relationship_merge_template


def test_artifact_root_requires_tenant_id() -> None:
    with pytest.raises(ValueError, match="tenant_id"):
        artifact_root(ontology_version="0.1.0", tenant_id="", backend="hydra")


def test_artifact_root_stamps_common_fields() -> None:
    assert artifact_root(
        ontology_version="0.1.0", tenant_id="demo", backend="hydra"
    ) == {
        "ontology_version": "0.1.0",
        "tenant_id": "demo",
        "backend": "hydra",
    }


def test_relationship_merge_template_sets_edge_tenant_id() -> None:
    cypher = relationship_merge_template(
        "WORKS_AT",
        from_label="Person",
        to_label="Organization",
        from_id_keys=["ext_id"],
        to_id_keys=["ext_id"],
    )
    assert "SET r += row.properties, r.tenant_id = $tenant_id" in cypher


def test_pending_review_merge_template_binds_tenant_id() -> None:
    cypher = pending_review_merge_template()
    assert cypher == (
        "MERGE (p:PendingReview {fingerprint: $fingerprint, tenant_id: $tenant_id})\n"
        "SET p += $properties, p.tenant_id = $tenant_id"
    )


def test_hydra_load_templates_includes_tenant_id_and_bound_cypher() -> None:
    out = hydra_load_templates(
        ontology_version="0.1.0",
        tenant_id="demo",
        entities={"Person": {"id_keys": ["ext_id"]}},
        relationships={
            "WORKS_AT": {
                "from": "Person",
                "to": "Organization",
                "from_id_keys": ["ext_id"],
                "to_id_keys": ["ext_id"],
            }
        },
    )
    assert out["tenant_id"] == "demo"
    assert out["ontology_version"] == "0.1.0"
    assert out["backend"] == "hydra"
    person = out["templates"]["entities"]["Person"]
    assert "tenant_id: $tenant_id" in person
    assert "n.tenant_id = $tenant_id" in person
    works = out["templates"]["relationships"]["WORKS_AT"]
    assert "r.tenant_id = $tenant_id" in works
    assert out["templates"]["pending_review"] == pending_review_merge_template()


def test_mcp_tool_descriptors_includes_tenant_id() -> None:
    out = mcp_tool_descriptors(
        ontology_version="0.1.0",
        tenant_id="demo",
        backend="hydra",
        allowed_entity_types=["Person", "Organization"],
        allowed_relationship_types=["WORKS_AT"],
    )
    assert out["tenant_id"] == "demo"
    assert out["ontology_version"] == "0.1.0"
    assert out["backend"] == "hydra"
    assert out["allowed_entity_types"] == ["Person", "Organization"]
    assert out["allowed_relationship_types"] == ["WORKS_AT"]
    assert out["filter_operators"] == ["eq"]
    assert out["tools"] == [
        "list_entity_types",
        "list_relationship_types",
        "search_entities",
        "run_cypher",
    ]


def test_mcp_tool_descriptors_rejects_empty_tenant_id() -> None:
    with pytest.raises(ValueError, match="tenant_id"):
        mcp_tool_descriptors(
            ontology_version="0.1.0",
            tenant_id="",
            backend="hydra",
            allowed_entity_types=["Person"],
            allowed_relationship_types=[],
        )
