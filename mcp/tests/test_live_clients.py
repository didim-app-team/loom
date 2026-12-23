"""TDD tests for live StoreClient / GraphExactClient / LoomIndexClient adapters."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from compiler.id_keys import entity_physical_id
from mcp.engine.clients import (
    FederatedGraphExactClient,
    HydraGraphClient,
    HydraLoomClient,
    PuppyGraphClient,
    StoreClientError,
)
from mcp.search import SearchEntityHit


def test_hydra_graph_client_decodes_typed_rows() -> None:
    calls: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    def fake_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        calls.append((url, headers, json.loads(data.decode())))
        resp = {
            "columns": ["ext_id", "_type", "name"],
            "rows": [
                [
                    {"type": "string", "value": "00126380"},
                    {"type": "node", "value": {"id": 123, "labels": ["Organization"]}},
                    {"type": "string", "value": "삼성전자"},
                ],
                [
                    {"type": "string", "value": "000660"},
                    {"type": "null", "value": None},
                    {"type": "null"},
                ],
            ],
        }
        return 200, json.dumps(resp).encode()

    client = HydraGraphClient(
        "http://localhost:8443",
        token="tok-1",
        entity_id_keys={"Organization": ("ext_id",)},
        post=fake_post,
    )
    rows = client.execute_fragment(
        query="MATCH (o:Organization {store_id: $store_id}) RETURN o.ext_id AS ext_id, o AS _type, o.name AS name LIMIT 2",
        params={"store_id": "hydra"},
    )
    assert len(calls) == 1
    assert calls[0][0] == "http://localhost:8443/v1/graphs/default/query"
    assert calls[0][1]["Authorization"] == "Bearer tok-1"
    assert rows[0]["ext_id"] == "00126380"
    assert rows[0]["name"] == "삼성전자"
    assert rows[1]["ext_id"] == "000660"
    assert rows[1]["name"] is None


def test_hydra_graph_client_rewrites_unwind_bindings_to_integer_id() -> None:
    captured: dict[str, Any] = {}

    def fake_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        captured.update(json.loads(data.decode()))
        return 200, json.dumps(
            {
                "columns": ["ext_id", "grp"],
                "rows": [
                    [
                        {"type": "string", "value": "00126380"},
                        {"type": "string", "value": "삼성"},
                    ]
                ],
            }
        ).encode()

    client = HydraGraphClient(
        "http://localhost:8443",
        token="tok",
        entity_id_keys={"Organization": ("ext_id",)},
        post=fake_post,
    )
    logical_q = (
        "UNWIND $bindings AS b\n"
        "MATCH (o:Organization {ext_id: b.ext_id, store_id: $store_id})"
        "-[:MEMBER_OF_GROUP]->(g:BusinessGroup {store_id: $store_id})\n"
        "RETURN o.ext_id AS ext_id, g.name AS grp LIMIT 50"
    )
    rows = client.execute_fragment(
        query=logical_q,
        params={"store_id": "hydra", "bindings": [{"ext_id": "00126380"}]},
    )
    expected_pid = entity_physical_id(
        "hydra", "Organization", ("ext_id",), {"ext_id": "00126380"}
    )
    assert "UNWIND $bindings AS _bid" in captured["query"]
    assert "id: _bid" in captured["query"]
    assert "b.ext_id" not in captured["query"]
    assert captured["parameters"]["bindings"] == [expected_pid]
    assert rows == [{"ext_id": "00126380", "grp": "삼성"}]


def test_hydra_graph_client_injects_physical_id_on_bound_node_pattern() -> None:
    captured: dict[str, Any] = {}

    def fake_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        captured.update(json.loads(data.decode()))
        return 200, json.dumps({"columns": ["grp"], "rows": [[{"type": "string", "value": "삼성"}]]}).encode()

    client = HydraGraphClient(
        "http://localhost:8443",
        token="tok",
        entity_id_keys={"Organization": ("ext_id",)},
        post=fake_post,
    )
    q = (
        "MATCH (g:BusinessGroup {store_id: $store_id})<-[:MEMBER_OF_GROUP]-"
        "(o:Organization {ext_id: $code, store_id: $store_id})\n"
        "RETURN g.name AS grp LIMIT 5"
    )
    rows = client.execute_fragment(query=q, params={"store_id": "hydra", "code": "00126380"})
    expected_pid = entity_physical_id(
        "hydra", "Organization", ("ext_id",), {"ext_id": "00126380"}
    )
    assert "id: $_loom_pid_0" in captured["query"]
    assert captured["parameters"]["_loom_pid_0"] == expected_pid
    assert rows == [{"grp": "삼성"}]


def test_hydra_graph_client_search_exact_uses_physical_id_when_id_keys_present() -> None:
    captured: dict[str, Any] = {}

    def fake_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        captured.update(json.loads(data.decode()))
        return 200, json.dumps(
            {
                "columns": ["ext_id", "name"],
                "rows": [[{"type": "string", "value": "00126380"}, {"type": "string", "value": "삼성전자"}]],
            }
        ).encode()

    client = HydraGraphClient(
        "http://localhost:8443",
        token="tok",
        entity_id_keys={"Organization": ("ext_id",)},
        post=fake_post,
    )
    hits = client.search_exact(
        store_id="hydra",
        filters={"ext_id": {"eq": "00126380"}},
        entity_type="Organization",
        limit=5,
    )
    expected_pid = entity_physical_id(
        "hydra", "Organization", ("ext_id",), {"ext_id": "00126380"}
    )
    assert captured["parameters"]["_pid"] == expected_pid
    assert "id: $_pid" in captured["query"]
    assert hits == [
        SearchEntityHit(
            id="Organization:00126380",
            type="Organization",
            name="삼성전자",
            keys={"ext_id": "00126380"},
        )
    ]


def test_puppy_graph_client_executes_submit_cypher_and_search_exact() -> None:
    calls: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    def fake_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        body = json.loads(data.decode())
        calls.append((url, headers, body))
        if "BalanceSheet" in body["query"]:
            resp = [
                {
                    "Keys": ["corp_code", "year", "report_code", "fs_div", "assets"],
                    "Values": ["00126380", "2024", "11011", "CFS", 514000000000.0],
                }
            ]
        else:
            resp = [{"Keys": ["ext_id", "name"], "Values": ["00126380", "삼성전자"]}]
        return 200, json.dumps(resp).encode()

    client = PuppyGraphClient(
        "http://localhost:8081",
        username="puppygraph",
        password="pw",
        entity_id_keys={
            "Organization": ("ext_id",),
            "BalanceSheet": ("corp_code", "year", "report_code", "fs_div"),
        },
        post=fake_post,
    )
    rows = client.execute_fragment(
        query="UNWIND $bindings AS b MATCH (o:Organization {ext_id: b.ext_id})-[:REPORTS_BS]->(bs:BalanceSheet) RETURN bs.corp_code AS corp_code, bs.year AS year, bs.report_code AS report_code, bs.fs_div AS fs_div, bs.assets AS assets",
        params={"bindings": [{"ext_id": "00126380"}]},
    )
    expected_auth = "Basic " + base64.b64encode(b"puppygraph:pw").decode()
    assert calls[0][0] == "http://localhost:8081/submitCypher"
    assert calls[0][1]["Authorization"] == expected_auth
    assert calls[0][2]["parameters"] == {"bindings": [{"ext_id": "00126380"}]}
    assert rows[0]["assets"] == 514000000000.0

    hits = client.search_exact(
        store_id="puppy",
        filters={"stock_code": {"eq": "005930"}},
        entity_type="Organization",
        limit=5,
    )
    assert hits == [
        SearchEntityHit(
            id="Organization:00126380",
            type="Organization",
            name="삼성전자",
            keys={"ext_id": "00126380"},
        )
    ]


def test_store_clients_raise_on_http_error() -> None:
    def bad_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        return 500, b"boom"

    with pytest.raises(StoreClientError):
        HydraGraphClient("http://h", token="t", post=bad_post).execute_fragment(
            query="MATCH (o:Organization) RETURN o.ext_id AS ext_id", params={}
        )
    with pytest.raises(StoreClientError):
        PuppyGraphClient("http://p", post=bad_post).execute_fragment(
            query="MATCH (o:Organization) RETURN o.ext_id AS ext_id", params={}
        )


class _FakeConn:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def execute(self, sql: str, params: tuple[Any, ...]) -> "_FakeConn":
        self.calls.append((sql, params))
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self.rows)


def test_hydra_loom_client_supports_name_and_vector_queries() -> None:
    conn = _FakeConn(
        [
            ("Organization:00126380", "Organization", {"ext_id": "00126380"}, "삼성전자", 0.94),
        ]
    )
    loom = HydraLoomClient(conn, embedder=lambda text: [0.25, -0.5])
    hits = loom.search_by_query(
        store_id="hydra",
        query="삼성전자",
        types=("Organization",),
        limit=10,
    )
    assert len(conn.calls) == 1
    sql, _ = conn.calls[0]
    assert "loom.nodes" in sql and "halfvec" in sql and "OPERATOR(public.<=>)" in sql
    assert "::public.halfvec" in sql
    assert hits == [
        SearchEntityHit(
            id="Organization:00126380",
            type="Organization",
            name="삼성전자",
            keys={"ext_id": "00126380"},
            score=0.94,
        )
    ]

    conn_no_vec = _FakeConn(
        [("Organization:00126380", "Organization", {"ext_id": "00126380"}, "삼성전자", 1.0)]
    )
    hits2 = HydraLoomClient(conn_no_vec).search_by_query(
        store_id="hydra",
        query="삼성",
        types=None,
        limit=5,
    )
    assert "ILIKE" in conn_no_vec.calls[0][0]
    assert hits2[0].keys == {"ext_id": "00126380"}


def test_federated_graph_exact_client_routes_by_store_id() -> None:
    class _Stub:
        def __init__(self, tag: str) -> None:
            self.tag = tag

        def search_exact(self, **kw: Any) -> list[SearchEntityHit]:
            return [
                SearchEntityHit(
                    id=f"{self.tag}:1",
                    type=kw["entity_type"] or "Organization",
                    name=self.tag,
                    keys={"ext_id": "1"},
                )
            ]

    fed = FederatedGraphExactClient({"hydra": _Stub("h"), "puppy": _Stub("p")})
    assert fed.search_exact(store_id="puppy", filters={}, entity_type="Organization", limit=1)[0].name == "p"
    with pytest.raises(StoreClientError):
        fed.search_exact(store_id="missing", filters={}, entity_type="Organization", limit=1)
