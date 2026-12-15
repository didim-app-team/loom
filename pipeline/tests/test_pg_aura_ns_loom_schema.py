"""M2: Hydra PG target — aura NS first, else aura-major CNPG; schema loom only."""

from __future__ import annotations

import pytest

from pipeline.pg_target import (
    AURA_COMPAT_IMAGE,
    AURA_NS,
    AURA_PG_CLUSTER,
    AURA_POOLER_HOST,
    LOOM_SCHEMA,
    AuraPgObservation,
    PgTargetError,
    assert_loom_table,
    loom_schema_ddl,
    parse_postgres_major,
    qualify_loom_table,
    resolve_pg_target,
)


def test_parse_postgres_major_from_cnpg_image() -> None:
    assert parse_postgres_major("ghcr.io/cloudnative-pg/postgresql:18.7-system-trixie") == 18
    assert parse_postgres_major(AURA_COMPAT_IMAGE) == 18


def test_parse_postgres_major_rejects_unknown() -> None:
    with pytest.raises(PgTargetError, match="major"):
        parse_postgres_major("postgres:latest")


def test_resolve_reuses_aura_when_cluster_ready() -> None:
    obs = AuraPgObservation(
        namespace=AURA_NS,
        cluster_name=AURA_PG_CLUSTER,
        ready=True,
        image_name="ghcr.io/cloudnative-pg/postgresql:18.7-system-trixie",
        pooler_host=AURA_POOLER_HOST,
        database="aura",
    )
    target = resolve_pg_target(obs)
    assert target.mode == "reuse_aura"
    assert target.schema == LOOM_SCHEMA
    assert target.search_path == LOOM_SCHEMA
    assert target.host == AURA_POOLER_HOST
    assert target.port == 5432
    assert target.database == "aura"
    assert target.postgres_major == 18
    assert target.family == "cnpg"
    assert target.install is None


def test_resolve_installs_same_major_cnpg_when_aura_missing() -> None:
    obs = AuraPgObservation(
        namespace=AURA_NS,
        cluster_name=None,
        ready=False,
        image_name=None,
        pooler_host=None,
        database=None,
    )
    target = resolve_pg_target(obs)
    assert target.mode == "install_cnpg"
    assert target.schema == LOOM_SCHEMA
    assert target.search_path == LOOM_SCHEMA
    assert target.family == "cnpg"
    assert target.postgres_major == parse_postgres_major(AURA_COMPAT_IMAGE)
    assert target.install is not None
    assert target.install.image_name == AURA_COMPAT_IMAGE
    assert target.install.namespace == "loom"
    assert target.install.cluster_name == "loom-pg"
    assert target.host.endswith(".loom.svc.cluster.local")
    assert LOOM_SCHEMA == target.schema


def test_resolve_install_uses_observed_aura_image_when_not_ready() -> None:
    """Cluster present but not ready: still fall back to install with that image."""
    obs = AuraPgObservation(
        namespace=AURA_NS,
        cluster_name=AURA_PG_CLUSTER,
        ready=False,
        image_name="ghcr.io/cloudnative-pg/postgresql:16.6",
        pooler_host=None,
        database="aura",
    )
    target = resolve_pg_target(obs)
    assert target.mode == "install_cnpg"
    assert target.postgres_major == 16
    assert target.install is not None
    assert target.install.image_name == "ghcr.io/cloudnative-pg/postgresql:16.6"


def test_resolve_rejects_non_aura_namespace_observation() -> None:
    obs = AuraPgObservation(
        namespace="other",
        cluster_name="pg",
        ready=True,
        image_name=AURA_COMPAT_IMAGE,
        pooler_host="pg.other.svc",
        database="db",
    )
    with pytest.raises(PgTargetError, match="aura"):
        resolve_pg_target(obs)


def test_schema_is_always_loom_never_public_or_aura_app() -> None:
    for obs in (
        AuraPgObservation(
            namespace=AURA_NS,
            cluster_name=AURA_PG_CLUSTER,
            ready=True,
            image_name=AURA_COMPAT_IMAGE,
            pooler_host=AURA_POOLER_HOST,
            database="aura",
        ),
        AuraPgObservation(
            namespace=AURA_NS,
            cluster_name=None,
            ready=False,
            image_name=None,
            pooler_host=None,
            database=None,
        ),
    ):
        target = resolve_pg_target(obs)
        assert target.schema == "loom"
        assert target.search_path == "loom"
        assert "public" not in (target.schema, target.search_path)


def test_qualify_and_assert_loom_table() -> None:
    assert qualify_loom_table("nodes") == "loom.nodes"
    assert qualify_loom_table("loom.rejected") == "loom.rejected"
    assert_loom_table("loom.er_pending")
    with pytest.raises(PgTargetError, match="loom"):
        qualify_loom_table("public.nodes")
    with pytest.raises(PgTargetError, match="loom"):
        assert_loom_table("aura.sessions")
    with pytest.raises(PgTargetError, match="loom"):
        qualify_loom_table("other.nodes")


def test_loom_schema_ddl() -> None:
    ddl = loom_schema_ddl()
    assert "CREATE SCHEMA IF NOT EXISTS loom" in ddl
    assert "public" not in ddl.lower().replace("if not exists loom", "")
