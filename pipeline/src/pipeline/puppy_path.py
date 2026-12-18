"""Puppy Stage1 — schema/catalog deploy only; no ER/vector (ARCHITECTURE §1.12 · §5.2)."""

from __future__ import annotations

import argparse
import base64
import json
import os
import urllib.error
import urllib.request
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Sequence

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from pipeline.paths import tenant_ontology_path, tenant_store_path
from pipeline.types import BatchMeta


class PuppyErVectorForbidden(ValueError):
    """Raised when Hydra-only ER/vector ops are invoked on a non-puppy assertion path."""


class PuppyDeployError(ValueError):
    """Invalid puppy_schema pins, missing secret_ref, or secret resolution failure."""


@dataclass(frozen=True)
class JdbcSecret:
    """Runtime JDBC credentials resolved from a catalog ``secret_ref``."""

    username: str
    password: str
    jdbc_uri: str


class SecretResolver(Protocol):
    def resolve_jdbc(self, secret_ref: str) -> JdbcSecret: ...


class PuppySchemaPoster(Protocol):
    """POST compiled schema to PuppyGraph ``/schema`` (smoke: content-type JSON)."""

    def post_schema(self, schema: Mapping[str, Any]) -> Mapping[str, Any]: ...


@dataclass
class PuppyDeployResult:
    ok: bool
    catalog_names: list[str] = field(default_factory=list)
    schema: dict[str, Any] = field(default_factory=dict)
    payload: dict[str, Any] = field(default_factory=dict)
    response: Mapping[str, Any] | None = None


def assert_puppy_no_er_vector(meta: BatchMeta) -> None:
    """Document Puppy Stage1: no extract/ER/embedding. Call at puppy path entry."""
    if meta.backend != "puppy":
        raise PuppyErVectorForbidden(
            "assert_puppy_no_er_vector requires backend='puppy' "
            "(Puppy 경로에 ER/벡터 없음 — Hydra-only)"
        )


def inject_catalog_jdbc(
    puppy_schema: Mapping[str, Any],
    *,
    secrets: SecretResolver,
) -> dict[str, Any]:
    """Replace each catalog ``secret_ref`` with PuppyGraph ``jdbc`` (compiler leaves refs only)."""
    out = deepcopy(dict(puppy_schema))
    catalogs = out.get("catalog")
    if not isinstance(catalogs, list) or not catalogs:
        raise PuppyDeployError("puppy_schema.catalog must be a non-empty list")

    resolved: list[dict[str, Any]] = []
    for i, entry in enumerate(catalogs):
        if not isinstance(entry, Mapping):
            raise PuppyDeployError(f"catalog[{i}] must be a mapping")
        name = entry.get("name")
        ctype = entry.get("type")
        secret_ref = entry.get("secret_ref")
        if not isinstance(name, str) or not name:
            raise PuppyDeployError(f"catalog[{i}].name must be a non-empty string")
        if not isinstance(ctype, str) or not ctype:
            raise PuppyDeployError(f"catalog[{name!r}].type must be a non-empty string")
        if not isinstance(secret_ref, str) or not secret_ref:
            raise PuppyDeployError(
                f"catalog[{name!r}] missing secret_ref "
                "(JDBC is injected at deploy, not compile)"
            )
        try:
            jdbc = secrets.resolve_jdbc(secret_ref)
        except Exception as exc:  # noqa: BLE001 — surface as deploy error
            raise PuppyDeployError(
                f"failed to resolve secret_ref {secret_ref!r} for catalog[{name!r}]: {exc}"
            ) from exc
        if not jdbc.username or not jdbc.jdbc_uri:
            raise PuppyDeployError(
                f"secret_ref {secret_ref!r} missing username or jdbc_uri"
            )
        resolved.append(
            {
                "name": name,
                "type": ctype,
                "jdbc": {
                    "username": jdbc.username,
                    "password": jdbc.password,
                    "jdbcUri": jdbc.jdbc_uri,
                },
            }
        )
    out["catalog"] = resolved
    return out


def puppy_schema_payload(schema: Mapping[str, Any]) -> dict[str, Any]:
    """PuppyGraph POST body: catalog/node/edge only (strip compiler envelope)."""
    for key in ("catalog", "node", "edge"):
        if key not in schema:
            raise PuppyDeployError(f"puppy_schema missing {key!r}")
    catalogs = schema["catalog"]
    if not isinstance(catalogs, list):
        raise PuppyDeployError("puppy_schema.catalog must be a list")
    for i, entry in enumerate(catalogs):
        if not isinstance(entry, Mapping):
            raise PuppyDeployError(f"catalog[{i}] must be a mapping")
        if "secret_ref" in entry:
            raise PuppyDeployError(
                "catalog still has secret_ref — call inject_catalog_jdbc first"
            )
        if "jdbc" not in entry:
            raise PuppyDeployError(f"catalog[{entry.get('name')!r}] missing jdbc")
    return {
        "catalog": deepcopy(list(catalogs)),
        "node": deepcopy(list(schema["node"])),
        "edge": deepcopy(list(schema["edge"])),
    }


def deploy_puppy_schema(
    puppy_schema: Mapping[str, Any],
    *,
    meta: BatchMeta,
    secrets: SecretResolver,
    poster: PuppySchemaPoster,
) -> PuppyDeployResult:
    """Stage1 puppy path: inject catalog secrets → POST /schema. No extract/ER/vector."""
    assert_puppy_no_er_vector(meta)

    backend = puppy_schema.get("backend")
    if backend != "puppy":
        raise PuppyDeployError(
            f"puppy_schema.backend must be 'puppy' (got {backend!r})"
        )
    store_id = puppy_schema.get("store_id")
    if store_id is not None and store_id != meta.store_id:
        raise PuppyDeployError(
            f"puppy_schema.store_id {store_id!r} must match batch store_id "
            f"{meta.store_id!r}"
        )
    tenant_id = puppy_schema.get("tenant_id")
    if meta.tenant_id is not None and tenant_id != meta.tenant_id:
        raise PuppyDeployError(
            f"puppy_schema.tenant_id {tenant_id!r} must match batch tenant_id "
            f"{meta.tenant_id!r}"
        )
    ontology_version = puppy_schema.get("ontology_version")
    if ontology_version != meta.ontology_version:
        raise PuppyDeployError(
            f"puppy_schema.ontology_version {ontology_version!r} must match batch "
            f"ontology_version {meta.ontology_version!r}"
        )

    injected = inject_catalog_jdbc(puppy_schema, secrets=secrets)
    payload = puppy_schema_payload(injected)
    response = poster.post_schema(payload)
    names = [str(c["name"]) for c in payload["catalog"]]
    return PuppyDeployResult(
        ok=True,
        catalog_names=names,
        schema=injected,
        payload=payload,
        response=response,
    )


class EnvJdbcSecrets:
    """Resolve catalog ``secret_ref`` ``env:PUPPY_PG`` from process env."""

    def resolve_jdbc(self, secret_ref: str) -> JdbcSecret:
        if secret_ref != "env:PUPPY_PG":
            raise PuppyDeployError(f"unsupported secret_ref {secret_ref!r}")
        password = os.environ.get("PUPPY_PG_PASSWORD", "")
        user = os.environ.get("PUPPY_PG_USER", "postgres")
        jdbc_uri = os.environ.get(
            "PUPPY_PG_JDBC_URI",
            "jdbc:postgresql://puppy-postgres.loom.svc.cluster.local:5432/postgres",
        )
        if not password:
            raise PuppyDeployError("missing PUPPY_PG_PASSWORD")
        return JdbcSecret(username=user, password=password, jdbc_uri=jdbc_uri)


class HttpPuppySchemaPoster:
    def __init__(self, *, url: str, username: str, password: str) -> None:
        self.url = url
        self.username = username
        self.password = password

    def post_schema(self, schema: Mapping[str, Any]) -> Mapping[str, Any]:
        token = base64.b64encode(f"{self.username}:{self.password}".encode()).decode()
        req = urllib.request.Request(
            self.url,
            data=json.dumps(schema).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Basic {token}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.URLError as exc:
            raise PuppyDeployError(f"puppy schema POST failed: {exc}") from exc
        if not body.strip():
            return {"ok": True}
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return {"raw": body}
        if isinstance(payload, dict):
            return payload
        return {"raw": payload}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deploy Puppy schema for a tenant catalog")
    parser.add_argument("--tenant-id", default="dart")
    parser.add_argument("--store-id", default="")
    parser.add_argument("--ontology", default="")
    parser.add_argument("--catalog", default="")
    parser.add_argument("--ontology-version", default="0.1.0")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--source-version", default="")
    parser.add_argument("--backend", default="puppy")
    parser.add_argument(
        "--puppy-url",
        default=os.environ.get("PUPPYGRAPH_URL", "http://127.0.0.1:8081/schema"),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    store_id_arg = args.store_id or args.backend
    catalog_path = args.catalog or tenant_store_path(
        args.tenant_id, store_id_arg, "catalog.yaml"
    )
    ontology_path = args.ontology or tenant_ontology_path(args.tenant_id)
    catalog = load_catalog(catalog_path)
    compiled = compile_artifacts(load_ontology(ontology_path), catalog)
    schema = compiled["puppy_schema"]
    store_id = str(catalog.get("store_id") or store_id_arg)
    meta = BatchMeta(
        run_id=args.run_id,
        store_id=store_id,
        ontology_version=args.ontology_version,
        backend=args.backend,
        source_version=args.source_version,
        started_at="",
        tenant_id=args.tenant_id,
    )
    poster = HttpPuppySchemaPoster(
        url=args.puppy_url,
        username=os.environ.get("PUPPYGRAPH_USER", "puppygraph"),
        password=os.environ.get("PUPPYGRAPH_PASSWORD", "puppygraph123"),
    )
    result = deploy_puppy_schema(
        schema, meta=meta, secrets=EnvJdbcSecrets(), poster=poster
    )
    print(json.dumps({"ok": result.ok, "catalog": result.catalog_names}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

