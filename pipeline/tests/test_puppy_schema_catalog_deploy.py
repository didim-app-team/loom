"""M2: Puppy Stage1 — puppy_schema.json + catalog secret 주입·배포만."""

from __future__ import annotations

from typing import Any, Mapping

import pytest

from pipeline.puppy_path import (
    JdbcSecret,
    PuppyDeployError,
    PuppyErVectorForbidden,
    assert_puppy_no_er_vector,
    deploy_puppy_schema,
    inject_catalog_jdbc,
    puppy_schema_payload,
)
from pipeline.types import BatchMeta


def _meta(*, backend: str = "puppy") -> BatchMeta:
    return BatchMeta(
        run_id="run-1",
        store_id="puppy",
        ontology_version="0.1.0",
        backend=backend,
        source_version="sv-1",
        started_at="2026-12-15T23:00:00Z",
        tenant_id="demo",
    )


def _compiled_schema() -> dict[str, Any]:
    return {
        "ontology_version": "0.1.0",
        "store_id": "puppy",
        "tenant_id": "demo",
        "backend": "puppy",
        "catalog": [
            {
                "name": "primary",
                "type": "postgresql",
                "secret_ref": "tenants/demo/primary",
            }
        ],
        "node": [
            {
                "label": "Person",
                "id": [{"name": "ext_id", "type": "STRING"}],
                "attribute": [
                    {"name": "ext_id", "type": "STRING"},
                    {"name": "name", "type": "STRING"},
                ],
                "dataSourceGroup": {
                    "externalDataSource": {
                        "enabled": True,
                        "catalog": "primary",
                        "schema": "public",
                        "table": "people",
                        "mappedField": [
                            {
                                "sourceFieldName": "id",
                                "targetFieldName": "ext_id",
                            }
                        ],
                    }
                },
            }
        ],
        "edge": [],
    }


class _MapSecrets:
    def __init__(self, mapping: Mapping[str, JdbcSecret]) -> None:
        self.mapping = dict(mapping)
        self.calls: list[str] = []

    def resolve_jdbc(self, secret_ref: str) -> JdbcSecret:
        self.calls.append(secret_ref)
        if secret_ref not in self.mapping:
            raise KeyError(secret_ref)
        return self.mapping[secret_ref]


class _RecordingPoster:
    def __init__(self, response: Mapping[str, Any] | None = None) -> None:
        self.posted: list[dict[str, Any]] = []
        self.response = dict(response or {"status": "ok"})

    def post_schema(self, schema: Mapping[str, Any]) -> Mapping[str, Any]:
        self.posted.append(dict(schema))
        return self.response


PRIMARY = JdbcSecret(
    username="postgres",
    password="postgres123",
    jdbc_uri="jdbc:postgresql://puppy-postgres.loom.svc:5432/postgres",
)


def test_inject_catalog_jdbc_replaces_secret_ref() -> None:
    secrets = _MapSecrets({"tenants/demo/primary": PRIMARY})
    out = inject_catalog_jdbc(_compiled_schema(), secrets=secrets)
    assert secrets.calls == ["tenants/demo/primary"]
    assert out["catalog"] == [
        {
            "name": "primary",
            "type": "postgresql",
            "jdbc": {
                "username": "postgres",
                "password": "postgres123",
                "jdbcUri": PRIMARY.jdbc_uri,
            },
        }
    ]
    assert "secret_ref" not in out["catalog"][0]
    # compiler envelope kept for validation; graph payload strips later
    assert out["store_id"] == "puppy"
    assert out["node"][0]["label"] == "Person"


def test_inject_requires_secret_ref_and_known_secret() -> None:
    with pytest.raises(PuppyDeployError, match="secret_ref"):
        inject_catalog_jdbc(
            {
                **_compiled_schema(),
                "catalog": [{"name": "primary", "type": "postgresql"}],
            },
            secrets=_MapSecrets({"tenants/demo/primary": PRIMARY}),
        )
    with pytest.raises(PuppyDeployError, match="secret_ref|resolve|missing"):
        inject_catalog_jdbc(
            _compiled_schema(),
            secrets=_MapSecrets({}),
        )


def test_puppy_schema_payload_strips_envelope() -> None:
    injected = inject_catalog_jdbc(
        _compiled_schema(),
        secrets=_MapSecrets({"tenants/demo/primary": PRIMARY}),
    )
    payload = puppy_schema_payload(injected)
    assert set(payload) == {"catalog", "node", "edge"}
    assert "tenant_id" not in payload
    assert "secret_ref" not in payload["catalog"][0]
    assert "jdbc" in payload["catalog"][0]


def test_deploy_puppy_schema_posts_injected_payload() -> None:
    secrets = _MapSecrets({"tenants/demo/primary": PRIMARY})
    poster = _RecordingPoster({"ok": True})
    result = deploy_puppy_schema(
        _compiled_schema(),
        meta=_meta(),
        secrets=secrets,
        poster=poster,
    )
    assert result.ok is True
    assert result.catalog_names == ["primary"]
    assert len(poster.posted) == 1
    body = poster.posted[0]
    assert set(body) == {"catalog", "node", "edge"}
    assert body["catalog"][0]["jdbc"]["jdbcUri"] == PRIMARY.jdbc_uri
    assert "secret_ref" not in body["catalog"][0]
    assert result.response == {"ok": True}


def test_deploy_rejects_hydra_and_mismatched_pins() -> None:
    secrets = _MapSecrets({"tenants/demo/primary": PRIMARY})
    poster = _RecordingPoster()
    with pytest.raises(PuppyErVectorForbidden):
        deploy_puppy_schema(
            _compiled_schema(),
            meta=_meta(backend="hydra"),
            secrets=secrets,
            poster=poster,
        )
    assert poster.posted == []

    with pytest.raises(PuppyDeployError, match="backend"):
        deploy_puppy_schema(
            {**_compiled_schema(), "backend": "hydra"},
            meta=_meta(),
            secrets=secrets,
            poster=poster,
        )

    with pytest.raises(PuppyDeployError, match="tenant_id"):
        deploy_puppy_schema(
            {**_compiled_schema(), "tenant_id": "other"},
            meta=_meta(),
            secrets=secrets,
            poster=poster,
        )

    with pytest.raises(PuppyDeployError, match="ontology_version"):
        deploy_puppy_schema(
            {**_compiled_schema(), "ontology_version": "9.9.9"},
            meta=_meta(),
            secrets=secrets,
            poster=poster,
        )


def test_deploy_does_not_run_extract_or_er_paths() -> None:
    """Puppy Stage1 is schema/catalog only — no hydra extract/ER/vector side effects."""
    assert_puppy_no_er_vector(_meta())
    secrets = _MapSecrets({"tenants/demo/primary": PRIMARY})
    poster = _RecordingPoster()
    deploy_puppy_schema(
        _compiled_schema(),
        meta=_meta(),
        secrets=secrets,
        poster=poster,
    )
    # Only one POST; no secret_ref leaked; no extra catalog entries invented.
    assert len(poster.posted) == 1
    assert len(poster.posted[0]["catalog"]) == 1
