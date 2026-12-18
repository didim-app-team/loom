"""Stage2 MCP — ontology-guarded query surface (ARCHITECTURE §6)."""

from __future__ import annotations

from mcp.cypher import (
    DEFAULT_LIMIT,
    MAX_DEPTH,
    MAX_LIMIT,
    RunCypherError,
    run_cypher,
)
from mcp.instance import (
    McpInstance,
    McpInstanceError,
    McpPin,
    OntologyVersionMismatch,
    StoreBinding,
)
from mcp.query_smoke import (
    PILOT_MCP_PIN,
    PILOT_ONTOLOGY_VERSION,
    QuerySmokeError,
    QuerySmokeObservation,
    run_pilot_mcp_query_smoke,
)
from mcp.search import (
    SearchEntitiesError,
    SearchEntityHit,
    resolve_search_route,
    search_entities,
)
from mcp.tools import (
    list_entity_types,
    list_relationship_types,
    run_cypher as tools_run_cypher,
    search_entities as tools_search_entities,
)

__version__ = "0.0.0"

__all__ = [
    "__version__",
    "DEFAULT_LIMIT",
    "MAX_DEPTH",
    "MAX_LIMIT",
    "McpInstance",
    "McpInstanceError",
    "McpPin",
    "OntologyVersionMismatch",
    "StoreBinding",
    "PILOT_MCP_PIN",
    "PILOT_ONTOLOGY_VERSION",
    "QuerySmokeError",
    "QuerySmokeObservation",
    "RunCypherError",
    "SearchEntitiesError",
    "SearchEntityHit",
    "list_entity_types",
    "list_relationship_types",
    "resolve_search_route",
    "run_cypher",
    "run_pilot_mcp_query_smoke",
    "search_entities",
    "tools_run_cypher",
    "tools_search_entities",
]
