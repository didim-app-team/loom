"""Store client protocol (mcp/DESIGN §10)."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class StoreClient(Protocol):
    def execute_fragment(
        self, *, query: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Run one fragment Cypher (already ``to_cypher`` + bind unwind)."""
        ...
