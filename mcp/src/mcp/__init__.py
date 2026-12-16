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
)
from mcp.search import (
    SearchEntitiesError,
    SearchEntityHit,
    resolve_search_route,
    search_entities,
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
    "RunCypherError",
    "SearchEntitiesError",
    "SearchEntityHit",
    "resolve_search_route",
    "run_cypher",
    "search_entities",
]
