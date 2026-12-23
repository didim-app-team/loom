"""Multi-store MCP live smoke runner for tenant pins (e.g. ``dart``)."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
from typing import Any

from compiler.compile import compile_tenant
from compiler.load import load_tenant
from mcp.engine.clients import (
    FederatedGraphExactClient,
    HydraGraphClient,
    HydraLoomClient,
    PuppyGraphClient,
    StoreClient,
)
from mcp.instance import McpInstance, McpPin
from mcp.search import GraphExactClient, LoomIndexClient, SearchEntityHit
from mcp.tools import (
    list_entity_types,
    list_relationship_types,
    run_cypher,
    search_entities,
)


class _EmptyLoomClient:
    def search_by_query(self, **kw: Any) -> list[SearchEntityHit]:
        return []


@dataclass
class LiveSmokeReport:
    pin: McpPin
    stores: list[str]
    entity_types: list[str]
    relationship_types: list[str]
    checks: dict[str, Any] = field(default_factory=dict)


def run_tenant_mcp_live_smoke(
    tenant_dir: Path | str,
    *,
    store_clients: Mapping[str, StoreClient],
    graph_client: GraphExactClient,
    loom_client: LoomIndexClient | None = None,
    sample_corp_code: str = "00126380",
    sample_query: str | None = None,
) -> LiveSmokeReport:
    """Compile tenant descriptors and verify single-store, duplicate-host merge, and cross-store bind join."""
    inputs = load_tenant(Path(tenant_dir))
    compiled = compile_tenant(inputs)
    descriptors = compiled["mcp_tool_descriptors"]
    expected_pin = McpPin(
        tenant_id=inputs.tenant_id,
        ontology_version=str(inputs.ontology["ontology_version"]),
    )
    instance = McpInstance.from_descriptors(
        descriptors,
        expected_pin=expected_pin,
        store_catalogs=list(inputs.stores.values()),
    )

    ent_surface = list_entity_types(instance)
    rel_surface = list_relationship_types(instance)
    loom = loom_client or _EmptyLoomClient()

    exact = search_entities(
        instance,
        filters={"ext_id": {"eq": sample_corp_code}},
        type="Organization",
        limit=5,
        loom_client=loom,
        graph_client=graph_client,
    )
    checks: dict[str, Any] = {
        "exact_search_hits": len(exact["entities"]),
        "exact_sample": exact["entities"][:2],
    }

    if sample_query and loom_client is not None:
        loom_res = search_entities(
            instance,
            query=sample_query,
            type="Organization",
            limit=5,
            loom_client=loom_client,
            graph_client=graph_client,
        )
        checks["loom_search_hits"] = len(loom_res["entities"])
        checks["loom_sample"] = loom_res["entities"][:2]

    # 1. Duplicate-host merge: Organization is hosted on both hydra and puppy in dart.
    dup_org = run_cypher(
        instance,
        query="MATCH (o:Organization {ext_id: $code}) RETURN o.ext_id AS ext_id, o.name AS name LIMIT 5",
        params={"code": sample_corp_code},
        store_clients=store_clients,
    )
    checks["duplicate_host_org_records"] = len(dup_org["records"])
    checks["duplicate_host_org_sample"] = dup_org["records"][:2]

    # 2. Duplicate-host relationship union: OFFICER_OF is hosted on both hydra and puppy in dart.
    if "OFFICER_OF" in instance.allowed_relationship_types:
        dup_rel = run_cypher(
            instance,
            query=(
                "MATCH (p:Person)-[:OFFICER_OF]->(o:Organization {ext_id: $code}) "
                "RETURN p.name AS person, o.name AS org LIMIT 10"
            ),
            params={"code": sample_corp_code},
            store_clients=store_clients,
        )
        checks["duplicate_host_officer_records"] = len(dup_rel["records"])
        checks["duplicate_host_officer_sample"] = dup_rel["records"][:3]

    # 3. Cross-store multi-hop bind join: Hydra MEMBER_OF_GROUP -> Organization -> Puppy REPORTS_BALANCE_SHEET -> BalanceSheet.
    if (
        "MEMBER_OF_GROUP" in instance.allowed_relationship_types
        and "REPORTS_BALANCE_SHEET" in instance.allowed_relationship_types
    ):
        cross = run_cypher(
            instance,
            query=(
                "MATCH (g:BusinessGroup)<-[:MEMBER_OF_GROUP]-(o:Organization {ext_id: $code})"
                "-[:REPORTS_BALANCE_SHEET]->(bs:BalanceSheet {year: '2025', fs_div: 'CFS'}) "
                "RETURN g.name AS group_name, o.name AS org, bs.year AS year, bs.total_assets AS total_assets "
                "LIMIT 5"
            ),
            params={"code": sample_corp_code},
            store_clients=store_clients,
        )
        checks["cross_store_group_bs_records"] = len(cross["records"])
        checks["cross_store_group_bs_sample"] = cross["records"][:3]

    return LiveSmokeReport(
        pin=instance.pin,
        stores=[s.store_id for s in instance.stores],
        entity_types=ent_surface["entity_types"],
        relationship_types=rel_surface["relationship_types"],
        checks=checks,
    )


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Run live multi-store MCP smoke against a tenant (default: dart)"
    )
    p.add_argument("--tenant-id", default="dart")
    p.add_argument("--tenants-root", default="tenants")
    p.add_argument("--hydra-url", default=os.environ.get("HYDRA_URL", "http://localhost:8443"))
    p.add_argument(
        "--hydra-token",
        default=os.environ.get("HYDRA_AUTH_TOKEN", "local-development-token-32-bytes"),
    )
    p.add_argument("--puppy-url", default=os.environ.get("PUPPY_URL", "http://localhost:8081"))
    p.add_argument("--puppy-user", default=os.environ.get("PUPPYGRAPH_USER", "puppygraph"))
    p.add_argument("--puppy-password", default=os.environ.get("PUPPYGRAPH_PASSWORD", "puppygraph123"))
    p.add_argument("--loom-dsn", default=os.environ.get("LOOM_PG_DSN", ""))
    p.add_argument("--embed-host", default=os.environ.get("OLLAMA_HOST", ""))
    p.add_argument("--embed-model", default="embeddinggemma-2:270m-mxfp8-text")
    p.add_argument("--corp-code", default="00126380")
    p.add_argument("--query", default="삼성전자")
    return p


def _ollama_embed_fn(host: str, model: str) -> Any:
    import urllib.request

    url = f"{host.rstrip('/')}/api/embed"

    def _embed(text: str) -> list[float]:
        req = urllib.request.Request(
            url,
            data=json.dumps({"model": model, "input": text}, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
        return [float(x) for x in parsed["embeddings"][0]]

    return _embed


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    tenant_dir = Path(args.tenants_root) / args.tenant_id
    descriptors = compile_tenant(load_tenant(tenant_dir))["mcp_tool_descriptors"]

    hydra = HydraGraphClient(
        args.hydra_url,
        token=args.hydra_token,
        descriptors=descriptors,
    )
    puppy = PuppyGraphClient(
        args.puppy_url,
        username=args.puppy_user,
        password=args.puppy_password,
        descriptors=descriptors,
    )
    embed_fn = _ollama_embed_fn(args.embed_host, args.embed_model) if args.embed_host else None
    loom = HydraLoomClient(args.loom_dsn, embedder=embed_fn) if args.loom_dsn else None

    report = run_tenant_mcp_live_smoke(
        tenant_dir,
        store_clients={"hydra": hydra, "puppy": puppy},
        graph_client=FederatedGraphExactClient({"hydra": hydra, "puppy": puppy}),
        loom_client=loom,
        sample_corp_code=args.corp_code,
        sample_query=args.query if loom else None,
    )
    print(json.dumps(asdict(report), ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
