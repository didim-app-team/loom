"""Hydra auxiliary Postgres target — aura NS first, else aura-major CNPG; schema ``loom`` only.

ARCHITECTURE §1.13 / pipeline DESIGN «인스턴스·스키마».
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

LOOM_SCHEMA = "loom"
AURA_NS = "aura"
AURA_PG_CLUSTER = "aura-pg"
AURA_POOLER_HOST = "aura-pg-pooler.aura.svc.cluster.local"
# Pin when aura cluster is absent — same major/family as lab aura-pg (CNPG).
AURA_COMPAT_IMAGE = "ghcr.io/cloudnative-pg/postgresql:18.7-system-trixie"
LOOM_FALLBACK_NS = "loom"
LOOM_FALLBACK_CLUSTER = "loom-pg"
DEFAULT_PG_PORT = 5432

_MAJOR_RE = re.compile(r":(\d+)(?:\.|$)")


class PgTargetError(ValueError):
    """Invalid PG observation, image, or non-loom schema/table."""


@dataclass(frozen=True)
class AuraPgObservation:
    """Cluster fact for ``aura`` NS (from kubectl / operator status)."""

    namespace: str
    cluster_name: str | None
    ready: bool
    image_name: str | None
    pooler_host: str | None
    database: str | None


@dataclass(frozen=True)
class CnpgInstallPlan:
    namespace: str
    cluster_name: str
    image_name: str
    database: str
    owner: str


@dataclass(frozen=True)
class PgTarget:
    """Resolved connection + schema contract for Hydra ER/index Postgres."""

    mode: Literal["reuse_aura", "install_cnpg"]
    schema: str
    search_path: str
    host: str
    port: int
    database: str
    postgres_major: int
    family: Literal["cnpg"]
    install: CnpgInstallPlan | None = None


def parse_postgres_major(image_name: str) -> int:
    """Extract PostgreSQL major from a CNPG-style image tag (``…:18.7-…``)."""
    if not image_name:
        raise PgTargetError("image_name is required to parse postgres major")
    m = _MAJOR_RE.search(image_name)
    if not m:
        raise PgTargetError(f"cannot parse postgres major from image: {image_name!r}")
    return int(m.group(1))


def qualify_loom_table(table: str) -> str:
    """Return ``loom.<name>``; reject any other schema qualifier."""
    name = (table or "").strip()
    if not name:
        raise PgTargetError("table name is required")
    if "." in name:
        schema, _, rest = name.partition(".")
        if schema != LOOM_SCHEMA or not rest or "." in rest:
            raise PgTargetError(f"loom schema required, got {table!r}")
        return f"{LOOM_SCHEMA}.{rest}"
    return f"{LOOM_SCHEMA}.{name}"


def assert_loom_table(table: str) -> str:
    """Validate a fully-qualified ``loom.*`` table reference."""
    qualified = qualify_loom_table(table)
    if not qualified.startswith(f"{LOOM_SCHEMA}."):
        raise PgTargetError(f"loom schema required, got {table!r}")
    return qualified


def loom_schema_ddl() -> str:
    """DDL that creates only the ``loom`` schema (no aura app / public objects)."""
    return "CREATE SCHEMA IF NOT EXISTS loom;"


def _fallback_host(cluster_name: str, namespace: str) -> str:
    return f"{cluster_name}-rw.{namespace}.svc.cluster.local"


def resolve_pg_target(obs: AuraPgObservation) -> PgTarget:
    """Prefer ready ``aura`` NS CNPG; otherwise plan same-major CNPG install.

    All modes lock ``schema`` / ``search_path`` to ``loom``.
    """
    if obs.namespace != AURA_NS:
        raise PgTargetError(f"observation namespace must be {AURA_NS!r}, got {obs.namespace!r}")

    if (
        obs.ready
        and obs.cluster_name == AURA_PG_CLUSTER
        and obs.pooler_host
    ):
        image = obs.image_name or AURA_COMPAT_IMAGE
        major = parse_postgres_major(image)
        return PgTarget(
            mode="reuse_aura",
            schema=LOOM_SCHEMA,
            search_path=LOOM_SCHEMA,
            host=obs.pooler_host,
            port=DEFAULT_PG_PORT,
            database=obs.database or "aura",
            postgres_major=major,
            family="cnpg",
            install=None,
        )

    image = obs.image_name or AURA_COMPAT_IMAGE
    major = parse_postgres_major(image)
    install = CnpgInstallPlan(
        namespace=LOOM_FALLBACK_NS,
        cluster_name=LOOM_FALLBACK_CLUSTER,
        image_name=image,
        database="loom",
        owner="loom",
    )
    return PgTarget(
        mode="install_cnpg",
        schema=LOOM_SCHEMA,
        search_path=LOOM_SCHEMA,
        host=_fallback_host(install.cluster_name, install.namespace),
        port=DEFAULT_PG_PORT,
        database=install.database,
        postgres_major=major,
        family="cnpg",
        install=install,
    )
