"""Tools entry → engine only; UNION-only cross-store forbidden.

ROADMAP M8 · mcp/DESIGN §1.4 · §2 · §8.4 · §9 · §14.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from mcp.engine import EngineError, StoreRef
from mcp.engine.clients import StoreClient
from mcp.instance import McpInstance
from mcp.tools import (
    list_entity_types,
    list_relationship_types,
    run_cypher,
    search_entities,
)


def _descriptors_two_store() -> dict[str, Any]:
    return {
        "ontology_version": "0.1.0",
        "tenant_id": "dart",
        "backend": "hydra",
        "stores": [
            {
                "store_id": "hydra",
                "backend": "hydra",
                "hosts": {
                    "entities": ["Person"],
                    "relationships": [],
                },
            },
            {
                "store_id": "puppy",
                "backend": "puppy",
                "hosts": {
                    "entities": ["Organization"],
                    "relationships": ["WORKS_AT"],
                },
            },
        ],
        "allowed_entity_types": ["Person", "Organization"],
        "allowed_relationship_types": ["WORKS_AT"],
        "entities": {
            "Person": {
                "id_keys": ["ext_id"],
                "properties": ["ext_id", "name"],
                "filterable": ["name"],
            },
            "Organization": {
                "id_keys": ["ext_id"],
                "properties": ["ext_id", "name"],
                "filterable": ["name"],
            },
        },
        "relationships": {
            "WORKS_AT": {
                "from": "Person",
                "to": "Organization",
                "properties": [],
                "default_direction": "out",
            }
        },
        "tools": [
            "list_entity_types",
            "list_relationship_types",
            "search_entities",
            "run_cypher",
        ],
    }


def _descriptors_single_hydra() -> dict[str, Any]:
    d = _descriptors_two_store()
    d["stores"] = [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "hosts": {
                "entities": ["Person", "Organization"],
                "relationships": ["WORKS_AT"],
            },
        }
    ]
    return d


class FakeStoreClient:
    def __init__(
        self,
        store: StoreRef,
        *,
        responses: list[list[dict[str, Any]]] | None = None,
    ) -> None:
        self.store = store
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._responses = list(responses or [])

    def execute_fragment(
        self, *, query: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        self.calls.append((query, dict(params)))
        if self._responses:
            return self._responses.pop(0)
        return []


class FakeLoom:
    def search_by_query(self, **kwargs: Any) -> list[Any]:
        from mcp.search import SearchEntityHit

        return [
            SearchEntityHit(
                id="p1",
                type="Person",
                name="Ada",
                keys={"ext_id": "001"},
                score=0.9,
            )
        ]


class FakeGraphExact:
    def search_exact(self, **kwargs: Any) -> list[Any]:
        from mcp.search import SearchEntityHit

        return [
            SearchEntityHit(
                id="o1",
                type="Organization",
                name="Acme",
                keys={"ext_id": "001"},
                score=None,
            )
        ]


def test_tools_module_does_not_import_as_is_cypher() -> None:
    """도구 SoR는 engine만 — As-Is ``mcp.cypher`` 정규식 경로 금지."""
    src = Path(__file__).resolve().parents[1] / "src" / "mcp" / "tools.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("mcp.cypher") or alias.name.startswith(
                    "mcp.cypher_ir"
                )
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert mod != "mcp.cypher"
            assert not (mod.startswith("mcp.cypher.") and "cypher_ir" not in mod)


def test_list_types_from_instance() -> None:
    inst = McpInstance.from_descriptors(_descriptors_single_hydra())
    assert list_entity_types(inst) == {
        "entity_types": ["Organization", "Person"],
        "ontology_version": "0.1.0",
    }
    assert list_relationship_types(inst) == {
        "relationship_types": ["WORKS_AT"],
        "ontology_version": "0.1.0",
    }


def test_run_cypher_rejects_union_clause() -> None:
    inst = McpInstance.from_descriptors(_descriptors_single_hydra())
    client = FakeStoreClient(StoreRef(store_id="hydra", backend="hydra"))
    with pytest.raises(EngineError) as ei:
        run_cypher(
            inst,
            query=(
                "MATCH (n:Person) RETURN n.name AS name "
                "UNION MATCH (m:Organization) RETURN m.name AS name"
            ),
            store_clients={"hydra": client},
        )
    assert ei.value.error == "unsupported_cypher"
    assert client.calls == []


def test_run_cypher_cross_store_uses_bind_join_not_union() -> None:
    inst = McpInstance.from_descriptors(_descriptors_two_store())
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[[{"person": "Ada", "ext_id": "001", "_type": "Person"}]],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[
            [
                {
                    "person": "Ada",
                    "org": "Acme",
                    "ext_id": "001",
                    "_type": "Person",
                }
            ]
        ],
    )
    out = run_cypher(
        inst,
        query=(
            "MATCH (p:Person {ext_id: $ext_id})-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        params={"ext_id": "001"},
        store_clients={"hydra": hydra, "puppy": puppy},
    )
    assert out["records"] == [{"person": "Ada", "org": "Acme"}]
    assert len(hydra.calls) == 1 and len(puppy.calls) == 1
    for client in (hydra, puppy):
        for q, _ in client.calls:
            assert " UNION " not in q.upper()
    assert "UNWIND $bindings" in puppy.calls[0][0]


def test_run_cypher_single_store_via_engine() -> None:
    inst = McpInstance.from_descriptors(_descriptors_single_hydra())
    client = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[[{"person": "Ada"}]],
    )
    out = run_cypher(
        inst,
        query="MATCH (p:Person) RETURN p.name AS person",
        store_clients={"hydra": client},
    )
    assert out == {"records": [{"person": "Ada"}]}
    assert "store_id: $store_id" in client.calls[0][0]
    assert isinstance(client, StoreClient)


def test_search_entities_via_engine_entry() -> None:
    """tools.search_entities → engine.execute_search (not As-Is-only side door)."""
    inst = McpInstance.from_descriptors(_descriptors_single_hydra())
    out = search_entities(
        inst,
        query="Ada",
        loom_client=FakeLoom(),
        graph_client=FakeGraphExact(),
    )
    assert out["entities"][0]["keys"] == {"ext_id": "001"}
    assert out["entities"][0]["name"] == "Ada"
