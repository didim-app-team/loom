"""Stage2 MCP — ontology-guarded query surface (ARCHITECTURE §6)."""

from __future__ import annotations

from mcp.instance import (
    McpInstance,
    McpInstanceError,
    McpPin,
    OntologyVersionMismatch,
)

__version__ = "0.0.0"

__all__ = [
    "__version__",
    "McpInstance",
    "McpInstanceError",
    "McpPin",
    "OntologyVersionMismatch",
]
