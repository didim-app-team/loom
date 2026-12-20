"""M7: fetch/opendart CLIs default to tenants/<id>/stores/<store_id>/ (+ ontology SSOT)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pipeline.fetch_source import FetchSourceResult, main as fetch_source_main
from pipeline.hydra_path import main as hydra_path_main
from pipeline.opendart import pg as opendart_pg
from pipeline.opendart.stake import DEFAULT_SOURCES as STAKE_DEFAULT_SOURCES
from pipeline.paths import tenant_ontology_path, tenant_store_path
from pipeline.puppy_path import main as puppy_path_main

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "pipeline" / "tests" / "fixtures" / "opendart"


def test_tenant_ontology_path_layout() -> None:
    assert tenant_ontology_path("dart") == "tenants/dart/ontology.yaml"
    assert tenant_ontology_path("demo") == "tenants/demo/ontology.yaml"


def test_stake_default_sources_uses_store_layout() -> None:
    assert Path(STAKE_DEFAULT_SOURCES) == Path(
        tenant_store_path("dart", "puppy", "sources.yaml")
    )


def test_fetch_source_cli_defaults_to_hydra_store_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def _fake_run(**kwargs: Any) -> FetchSourceResult:
        seen.update(kwargs)
        return FetchSourceResult(
            source_version="opendart:test",
            document_count=0,
            ingest_path=tmp_path / "ingest.jsonl",
        )

    monkeypatch.setattr("pipeline.fetch_source.run_fetch_source", _fake_run)
    assert fetch_source_main(["--tenant-id", "dart", "--out-dir", str(tmp_path)]) == 0
    assert seen["sources_path"] == tenant_store_path("dart", "hydra", "sources.yaml")
    assert seen["out_dir"] == str(tmp_path)


def test_opendart_pg_cli_defaults_to_puppy_store_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def _fake_tables(sources_path: str | Path) -> Any:
        seen["sources_path"] = str(sources_path)
        return opendart_pg.tables_from_fixture_dir(FIXTURE_DIR)

    monkeypatch.setattr(opendart_pg, "tables_from_sources", _fake_tables)
    sql_out = tmp_path / "out.sql"
    assert (
        opendart_pg.main(
            [
                "--tenant-id",
                "dart",
                "--sql-out",
                str(sql_out),
            ]
        )
        == 0
    )
    assert seen["sources_path"] == tenant_store_path("dart", "puppy", "sources.yaml")
    assert sql_out.is_file()


def test_hydra_path_cli_defaults_ontology_and_catalog(tmp_path: Path) -> None:
    ingest = tmp_path / "ingest.jsonl"
    ingest.write_text(
        (FIXTURE_DIR / "ingest.jsonl").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rc = hydra_path_main(
        [
            "--ingest",
            str(ingest),
            "--out-dir",
            str(tmp_path),
            "--run-id",
            "run-cli-defaults",
            "--tenant-id",
            "dart",
            "--store-id",
            "hydra",
            "--ontology-version",
            "0.3.0",
            "--source-version",
            "opendart:test",
            "--backend",
            "hydra",
        ]
    )
    assert rc == 0
    summary = (tmp_path / "pre_er.json").read_text(encoding="utf-8")
    assert "run-cli-defaults" in summary


def test_puppy_path_cli_defaults_ontology_and_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def _fake_deploy(schema: dict[str, Any], *, meta: Any, secrets: Any, poster: Any) -> Any:
        seen["schema_store_id"] = schema.get("store_id")
        seen["meta_store_id"] = meta.store_id
        return type("R", (), {"ok": True, "catalog_names": ["dart"]})()

    monkeypatch.setattr("pipeline.puppy_path.deploy_puppy_schema", _fake_deploy)
    assert puppy_path_main(["--tenant-id", "dart", "--run-id", "run-puppy-defaults"]) == 0
    assert seen["schema_store_id"] == "puppy"
    assert seen["meta_store_id"] == "puppy"
