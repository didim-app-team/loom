"""TDD tests for ``mcp.live_smoke`` against ``tenants/dart``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.engine.clients import FederatedGraphExactClient
from mcp.live_smoke import run_tenant_mcp_live_smoke
from mcp.search import SearchEntityHit

ROOT = Path(__file__).resolve().parents[2]


class _FakeStore:
    def __init__(self, store_id: str) -> None:
        self.store_id = store_id
        self.queries: list[str] = []

    def execute_fragment(self, *, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        self.queries.append(query)
        if self.store_id == "hydra":
            if "MEMBER_OF_GROUP" in query:
                return [{"ext_id": "00126380", "org": "삼성전자", "group_name": "삼성"}]
            if "OFFICER_OF" in query:
                return [{"corp_code": "00126380", "ext_id": "노태문|196811", "person": "노태문", "org": "삼성전자"}]
            return [{"ext_id": "00126380", "name": "삼성전자"}]
        if "REPORTS_BALANCE_SHEET" in query:
            assert "o.ext_id AS ext_id" in query
            return [{"ext_id": "00126380", "org": "삼성전자", "year": "2025", "total_assets": 514000000000.0}]
        if "OFFICER_OF" in query:
            return [{"corp_code": "00126380", "ext_id": "전영현", "person": "전영현", "org": "삼성전자"}]
        return [{"ext_id": "00126380", "name": "삼성전자", "stock_code": "005930"}]

    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]:
        return [
            SearchEntityHit(
                id=f"{entity_type}:00126380",
                type=entity_type or "Organization",
                name="삼성전자",
                keys={"ext_id": "00126380"},
            )
        ]


class _FakeLoom:
    def search_by_query(self, **kw: Any) -> list[SearchEntityHit]:
        return [
            SearchEntityHit(
                id="Organization:00126380",
                type="Organization",
                name="삼성전자",
                keys={"ext_id": "00126380"},
                score=0.98,
            )
        ]


def test_run_tenant_mcp_live_smoke_exercises_dart_federation() -> None:
    hydra = _FakeStore("hydra")
    puppy = _FakeStore("puppy")
    report = run_tenant_mcp_live_smoke(
        ROOT / "tenants" / "dart",
        store_clients={"hydra": hydra, "puppy": puppy},
        graph_client=FederatedGraphExactClient({"hydra": hydra, "puppy": puppy}),
        loom_client=_FakeLoom(),
        sample_corp_code="00126380",
        sample_query="삼성전자",
    )
    assert report.pin.tenant_id == "dart"
    assert report.stores == ["hydra", "puppy"]
    assert report.checks["exact_search_hits"] >= 1
    assert report.checks["loom_search_hits"] >= 1
    assert report.checks["duplicate_host_org_records"] >= 1
    assert report.checks["duplicate_host_officer_records"] == 2
    assert report.checks["cross_store_group_bs_records"] >= 1
    assert any("UNWIND $bindings" in q for q in puppy.queries + hydra.queries)
