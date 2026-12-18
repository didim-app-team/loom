"""M4: pilot-tenant MCP query smoke on the same pin as Pipeline batch.

Loads ``tenants/demo/ontology.yaml`` + ``tenants/<id>/stores/<store_id>/catalog.yaml`` via compiler,
pins ``McpInstance`` to demo/0.1.0 (Hydra store catalog), then exercises list surface,
``search_entities`` (query + filters), and guarded ``run_cypher``.
Live Hydra/PG clients stay injectable ports — library-first like ``pipeline.batch``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from mcp.cypher import GraphCypherClient, run_cypher
from mcp.instance import McpInstance, McpPin
from mcp.search import GraphExactClient, LoomIndexClient, search_entities

PILOT_ONTOLOGY_VERSION = "0.1.0"
PILOT_BACKEND = "hydra"
PILOT_MCP_PIN = McpPin(
    tenant_id="demo",
    ontology_version=PILOT_ONTOLOGY_VERSION,
)

_DEFAULT_QUERY = "Ada"
_DEFAULT_FILTERS: dict[str, Any] = {"name": {"eq": "Acme"}}
_DEFAULT_CYPHER = (
    "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
    "RETURN p.name AS person, o.name AS org"
)


class QuerySmokeError(ValueError):
    """Pilot MCP smoke cannot run (wrong catalog pin / missing artifacts)."""


@dataclass
class QuerySmokeObservation:
    """Pin + Stage2 tool hit counts for M4 MCP query smoke."""

    pin: McpPin
    entity_types: list[str]
    relationship_types: list[str]
    query_hit_count: int
    filter_hit_count: int
    cypher_record_count: int
    query_entities: list[dict[str, Any]] = field(default_factory=list)
    filter_entities: list[dict[str, Any]] = field(default_factory=list)
    cypher_records: list[dict[str, Any]] = field(default_factory=list)


def _resolve_ontology_catalog(
    *,
    ontology: Mapping[str, Any] | None,
    catalog: Mapping[str, Any] | None,
    ontology_path: Path | str | None,
    catalog_path: Path | str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if ontology is None:
        if ontology_path is None:
            raise QuerySmokeError("ontology or ontology_path required")
        ontology = load_ontology(ontology_path)
    if catalog is None:
        if catalog_path is None:
            raise QuerySmokeError("catalog or catalog_path required")
        catalog = load_catalog(catalog_path)
    return dict(ontology), dict(catalog)


def run_pilot_mcp_query_smoke(
    *,
    loom_client: LoomIndexClient,
    graph_client: GraphExactClient,
    graph_cypher_client: GraphCypherClient,
    ontology: Mapping[str, Any] | None = None,
    catalog: Mapping[str, Any] | None = None,
    ontology_path: Path | str | None = None,
    catalog_path: Path | str | None = None,
    query: str = _DEFAULT_QUERY,
    filters: Mapping[str, Any] | None = None,
    cypher_query: str = _DEFAULT_CYPHER,
    expected_pin: McpPin = PILOT_MCP_PIN,
) -> QuerySmokeObservation:
    """Run Stage2 MCP tools against the pilot Hydra pin (same as Pipeline batch)."""
    ont, cat = _resolve_ontology_catalog(
        ontology=ontology,
        catalog=catalog,
        ontology_path=ontology_path,
        catalog_path=catalog_path,
    )
    if cat.get("backend") != PILOT_BACKEND:
        raise QuerySmokeError(
            f"pilot MCP smoke requires backend={PILOT_BACKEND!r}, "
            f"got {cat.get('backend')!r}"
        )
    ontology_version = str(cat.get("ontology_version") or "")
    if ontology_version != expected_pin.ontology_version:
        raise QuerySmokeError(
            f"pilot ontology_version must be {expected_pin.ontology_version!r}, "
            f"got {ontology_version!r}"
        )
    if str(cat.get("tenant_id") or "") != expected_pin.tenant_id:
        raise QuerySmokeError(
            f"pilot tenant_id must be {expected_pin.tenant_id!r}, "
            f"got {cat.get('tenant_id')!r}"
        )
    if str(ont.get("ontology_version") or "") != ontology_version:
        raise QuerySmokeError("ontology.ontology_version must match catalog pin")

    artifacts = compile_artifacts(ont, cat)
    descriptors = artifacts.get("mcp_tool_descriptors")
    if not isinstance(descriptors, Mapping):
        raise QuerySmokeError("compile artifacts missing mcp_tool_descriptors")

    instance = McpInstance.from_descriptors(
        descriptors,
        expected_pin=expected_pin,
        store_catalogs=[cat],
    )

    filter_payload = dict(filters) if filters is not None else dict(_DEFAULT_FILTERS)

    query_result = search_entities(
        instance,
        query=query,
        loom_client=loom_client,
        graph_client=graph_client,
    )
    filter_result = search_entities(
        instance,
        filters=filter_payload,
        loom_client=loom_client,
        graph_client=graph_client,
    )
    cypher_result = run_cypher(
        instance,
        query=cypher_query,
        graph_client=graph_cypher_client,
    )

    query_entities = list(query_result.get("entities") or [])
    filter_entities = list(filter_result.get("entities") or [])
    cypher_records = list(cypher_result.get("records") or [])

    return QuerySmokeObservation(
        pin=instance.pin,
        entity_types=list(instance.allowed_entity_types),
        relationship_types=list(instance.allowed_relationship_types),
        query_hit_count=len(query_entities),
        filter_hit_count=len(filter_entities),
        cypher_record_count=len(cypher_records),
        query_entities=query_entities,
        filter_entities=filter_entities,
        cypher_records=cypher_records,
    )
