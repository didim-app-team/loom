"""MCP tool handlers — thin entry; federation via engine only (mcp/DESIGN §2 · §9).

``run_cypher`` / ``search_entities`` call ``engine.execute_*`` only.
As-Is ``mcp.cypher`` regex guards are not on the tool path (UNION-only / cross-store
completion via string UNION is forbidden — Core IR rejects UNION; engine bind-joins).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from mcp.engine import execute_cypher_query, execute_search
from mcp.engine.clients import StoreClient
from mcp.engine.types import ExecLimits
from mcp.instance import McpInstance
from mcp.search import GraphExactClient, LoomIndexClient


def list_entity_types(instance: McpInstance) -> dict[str, Any]:
    """Return allowlisted entity types + ontology_version (DESIGN §9.1)."""
    return {
        "entity_types": sorted(instance.allowed_entity_types),
        "ontology_version": instance.pin.ontology_version,
    }


def list_relationship_types(instance: McpInstance) -> dict[str, Any]:
    """Return allowlisted relationship types + ontology_version (DESIGN §9.1)."""
    return {
        "relationship_types": sorted(instance.allowed_relationship_types),
        "ontology_version": instance.pin.ontology_version,
    }


def run_cypher(
    instance: McpInstance,
    *,
    query: str,
    params: Mapping[str, Any] | None = None,
    store_clients: Mapping[str, StoreClient],
    limits: ExecLimits | None = None,
) -> dict[str, Any]:
    """Tool entry for Cypher — engine only (parse→guard→plan→bind join)."""
    return execute_cypher_query(
        query,
        descriptors=instance.descriptors,
        store_clients=store_clients,
        params=params,
        limits=limits,
    )


def search_entities(
    instance: McpInstance,
    *,
    query: str | None = None,
    type: str | None = None,
    types: Sequence[str] | None = None,
    filters: Mapping[str, Any] | None = None,
    limit: int = 20,
    loom_client: LoomIndexClient,
    graph_client: GraphExactClient,
) -> dict[str, Any]:
    """Tool entry for search — ``engine.execute_search`` only."""
    return execute_search(
        instance,
        query=query,
        type=type,
        types=types,
        filters=filters,
        limit=limit,
        loom_client=loom_client,
        graph_client=graph_client,
    )
