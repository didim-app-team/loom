"""Puppy Stage1 — schema/catalog deploy only; no ER/vector (ARCHITECTURE §1.12 · §5.2)."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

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
    tenant_id = puppy_schema.get("tenant_id")
    if tenant_id != meta.tenant_id:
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
