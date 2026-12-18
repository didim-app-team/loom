"""String → guarded IR → execute (mcp/DESIGN §2 · §9 tools boundary)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from mcp.cypher_ir.guard import GuardReject, OntologyView, guard
from mcp.cypher_ir.parse import UnsupportedCypher, parse
from mcp.engine.clients import StoreClient
from mcp.engine.executor import execute_cypher
from mcp.engine.types import EngineError, ExecLimits
from mcp.instance import McpInstance
from mcp.search import (
    GraphExactClient,
    LoomIndexClient,
    SearchEntitiesError,
    search_entities as _search_entities_impl,
)


def execute_cypher_query(
    query: str,
    *,
    descriptors: Mapping[str, Any],
    store_clients: Mapping[str, StoreClient],
    params: Mapping[str, Any] | None = None,
    limits: ExecLimits | None = None,
) -> dict[str, Any]:
    """Parse + guard + plan/execute. Tools call this — not As-Is ``cypher.py``."""
    if not isinstance(query, str) or not query.strip():
        raise EngineError("query must be a non-empty string", error="invalid_cypher_args")
    try:
        ir = guard(parse(query), OntologyView.from_descriptors(descriptors))
    except UnsupportedCypher as exc:
        raise EngineError(str(exc), error=getattr(exc, "error", "unsupported_cypher")) from exc
    except GuardReject as exc:
        raise EngineError(str(exc), error=exc.error) from exc
    return execute_cypher(
        ir,
        descriptors=descriptors,
        store_clients=store_clients,
        params=params,
        limits=limits,
    )


def execute_search(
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
    """Engine entry for ``search_entities`` (DESIGN §7.3 · §9.2).

    Signal routing stays in ``search`` helpers; tools must not call them directly.
    """
    try:
        return _search_entities_impl(
            instance,
            query=query,
            type=type,
            types=types,
            filters=filters,
            limit=limit,
            loom_client=loom_client,
            graph_client=graph_client,
        )
    except SearchEntitiesError as exc:
        raise EngineError(str(exc), error=exc.error) from exc
