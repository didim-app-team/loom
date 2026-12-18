"""Hydra fetch-source: Open DART → ingest.jsonl (no live network)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import pytest

from pipeline.fetch_source import (
    FetchSourceError,
    resolve_secret_ref,
    run_fetch_source,
)
from pipeline.opendart.fetch import documents_from_opendart
from pipeline.hydra_path import main as hydra_path_main
from pipeline.ingest import ingest_documents

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "pipeline" / "tests" / "fixtures" / "opendart"
SOURCES = ROOT / "tenants" / "dart" / "stores" / "hydra" / "sources.yaml"
SECRET = "test-dart-key-not-real"


class _FakeGetter:
    def __init__(self, payloads: dict[str, dict[str, Any]]) -> None:
        self.payloads = payloads
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]:
        self.calls.append((url, dict(params)))
        for key, payload in self.payloads.items():
            if key in url:
                return dict(payload)
        raise AssertionError(f"unexpected url {url}")


def _fixture_payloads() -> dict[str, dict[str, Any]]:
    return {
        "company.json": json.loads((FIXTURE_DIR / "company.json").read_text(encoding="utf-8")),
        "exctvSttus.json": json.loads(
            (FIXTURE_DIR / "exctv_sttus.json").read_text(encoding="utf-8")
        ),
    }


def test_resolve_secret_ref_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", SECRET)
    assert resolve_secret_ref("env:DART_CRTFC_KEY") == SECRET


def test_resolve_secret_ref_missing_env_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DART_CRTFC_KEY", raising=False)
    with pytest.raises(FetchSourceError, match="DART_CRTFC_KEY"):
        resolve_secret_ref("env:DART_CRTFC_KEY")


def test_documents_from_opendart_match_ingest_fixture() -> None:
    company = json.loads((FIXTURE_DIR / "company.json").read_text(encoding="utf-8"))
    executives = json.loads((FIXTURE_DIR / "exctv_sttus.json").read_text(encoding="utf-8"))
    docs = documents_from_opendart(
        corp_code="00100000",
        company=company,
        executives=executives,
    )
    expected = [
        json.loads(line)
        for line in (FIXTURE_DIR / "ingest.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert docs == expected
    loaded = ingest_documents(docs)
    assert loaded[0].fields["ext_id"] == "00100000"
    assert isinstance(loaded[0].fields["ext_id"], str)


def test_fetch_uses_requested_corp_code_when_company_omits_it() -> None:
    company = {
        "status": "000",
        "corp_name": "예시전자",
        "stock_code": "000000",
        "ceo_nm": "홍길동",
    }
    executives = {"status": "013", "message": "조회된 데이타가 없습니다.", "list": []}
    docs = documents_from_opendart(
        corp_code="00100000",
        company=company,
        executives=executives,
    )
    assert docs[0]["fields"]["ext_id"] == "00100000"
    assert all(row["fields"].get("type") != "Person" for row in docs)


def test_run_fetch_source_writes_ingest_and_hides_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", SECRET)
    getter = _FakeGetter(_fixture_payloads())
    result = run_fetch_source(
        sources_path=SOURCES,
        out_dir=tmp_path,
        getter=getter,
        fetched_at="2026-12-17T00:00:00Z",
        corp_codes=["00100000"],
    )
    ingest_path = tmp_path / "ingest.jsonl"
    assert ingest_path.is_file()
    rows = [
        json.loads(line)
        for line in ingest_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [row["source_id"] for row in rows][0] == "opendart:company:00100000"
    assert result.source_version == "opendart:2025:11011:2026-12-17T00:00:00Z"
    dumped = ingest_path.read_text(encoding="utf-8")
    assert SECRET not in dumped
    assert SECRET not in (tmp_path / "source_version").read_text(encoding="utf-8")
    for _url, params in getter.calls:
        assert params["crtfc_key"] == SECRET
        assert params["corp_code"] == "00100000"


def test_opendart_status_020_fails_without_retry_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", SECRET)
    getter = _FakeGetter(
        {
            "company.json": {
                "status": "020",
                "message": "요청 제한을 초과하였습니다.",
            }
        }
    )
    with pytest.raises(FetchSourceError, match="020"):
        run_fetch_source(
            sources_path=SOURCES,
            out_dir=tmp_path,
            getter=getter,
            fetched_at="2026-12-17T00:00:00Z",
            corp_codes=["00100000"],
        )


def test_opendart_status_013_is_empty_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", SECRET)
    getter = _FakeGetter(
        {
            "company.json": {"status": "013", "message": "조회된 데이타가 없습니다."},
            "exctvSttus.json": {"status": "013", "message": "조회된 데이타가 없습니다."},
        }
    )
    result = run_fetch_source(
        sources_path=SOURCES,
        out_dir=tmp_path,
        getter=getter,
        fetched_at="2026-12-17T00:00:00Z",
        corp_codes=["00100000"],
    )
    assert result.document_count == 0
    assert (tmp_path / "ingest.jsonl").read_text(encoding="utf-8") == ""


def test_hydra_path_cli_reads_fetch_ingest(tmp_path: Path) -> None:
    ingest = tmp_path / "ingest.jsonl"
    ingest.write_text((FIXTURE_DIR / "ingest.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
    rc = hydra_path_main(
        [
            "--ingest",
            str(ingest),
            "--out-dir",
            str(tmp_path),
            "--run-id",
            "run-fetch-1",
            "--tenant-id",
            "dart",
            "--ontology-version",
            "0.1.0",
            "--source-version",
            "opendart:2025:11011:test",
            "--backend",
            "hydra",
            "--ontology",
            str(ROOT / "tenants" / "demo" / "ontology.yaml"),
            "--catalog",
            str(ROOT / "tenants" / "dart" / "stores" / "hydra" / "catalog.yaml"),
        ]
    )
    assert rc == 0
    summary = json.loads((tmp_path / "pre_er.json").read_text(encoding="utf-8"))
    assert summary["run_id"] == "run-fetch-1"
    assert summary["ok_entity_count"] >= 2
    assert summary["ok_relationship_count"] >= 1
