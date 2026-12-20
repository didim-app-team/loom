"""Canonical YAML + tenant catalog → compile artifacts (ARCHITECTURE §4)."""

from __future__ import annotations

from compiler.artifacts import (
    artifact_root,
    extract_schema,
    hydra_load_templates,
    mcp_entity_descriptors,
    mcp_relationship_descriptors,
    mcp_tool_descriptors,
    normalize_hosts,
    pending_review_policy,
    puppy_schema,
)
from compiler.compile import compile_artifacts, compile_tenant
from compiler.id_keys import (
    entity_physical_id,
    node_merge_template,
    pending_review_merge_template,
    physical_id,
    relationship_merge_template,
    relationship_physical_id,
)
from compiler.load import TenantInputs, load_catalog, load_ontology, load_tenant
from compiler.validate import (
    validate_document_mappings,
    validate_hosts_coverage,
    validate_ontology,
    validate_store_hosts,
)

__version__ = "0.0.0"

__all__ = [
    "__version__",
    "TenantInputs",
    "artifact_root",
    "compile_artifacts",
    "compile_tenant",
    "entity_physical_id",
    "extract_schema",
    "hydra_load_templates",
    "load_catalog",
    "load_ontology",
    "load_tenant",
    "mcp_entity_descriptors",
    "mcp_relationship_descriptors",
    "mcp_tool_descriptors",
    "node_merge_template",
    "normalize_hosts",
    "pending_review_merge_template",
    "pending_review_policy",
    "physical_id",
    "puppy_schema",
    "relationship_merge_template",
    "relationship_physical_id",
    "validate_document_mappings",
    "validate_hosts_coverage",
    "validate_ontology",
    "validate_store_hosts",
]
