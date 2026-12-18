"""MCP federation engine — plan · bind join · execute (mcp/DESIGN §6–§8)."""

from mcp.engine.coverage import Coverage, build_coverage
from mcp.engine.executor import execute_cypher
from mcp.engine.join import dedupe_by_keys, dedupe_by_keys_and_props, hash_join, project_rows
from mcp.engine.planner import plan_cypher
from mcp.engine.query import execute_cypher_query, execute_search
from mcp.engine.types import (
    BindingRow,
    BindingSlot,
    EngineError,
    ExecLimits,
    Fragment,
    OutputSlot,
    Plan,
    StoreRef,
)

__all__ = [
    "BindingRow",
    "BindingSlot",
    "Coverage",
    "EngineError",
    "ExecLimits",
    "Fragment",
    "OutputSlot",
    "Plan",
    "StoreRef",
    "build_coverage",
    "dedupe_by_keys",
    "dedupe_by_keys_and_props",
    "execute_cypher",
    "execute_cypher_query",
    "execute_search",
    "hash_join",
    "plan_cypher",
    "project_rows",
]
