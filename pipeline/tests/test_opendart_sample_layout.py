"""Open DART sample layout: git fixtures + tenant sources plan (not live fetch)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import yaml

from pipeline.ingest import ingest_documents

ROOT = Path(__file__).resolve().parents[2]
DART_CATALOG = ROOT / "tenants" / "dart" / "stores" / "hydra" / "catalog.yaml"
SOURCES = ROOT / "tenants" / "dart" / "stores" / "hydra" / "sources.yaml"
DEMO_CATALOG = ROOT / "tenants" / "demo" / "stores" / "hydra" / "catalog.yaml"
FIXTURE_DIR = ROOT / "pipeline" / "tests" / "fixtures" / "opendart"
INGEST = FIXTURE_DIR / "ingest.jsonl"
COMPANY = FIXTURE_DIR / "company.json"
EXCTV = FIXTURE_DIR / "exctv_sttus.json"
DATA_README = ROOT / "data" / "README.md"


def test_dart_tenant_is_hydra_pilot_and_demo_pin_remains() -> None:
    dart = yaml.safe_load(DART_CATALOG.read_text(encoding="utf-8"))
    assert dart["tenant_id"] == "dart"
    assert dart["store_id"] == "hydra"
    assert dart["backend"] == "hydra"
    assert dart["ontology_version"] == "0.4.1"
    demo = yaml.safe_load(DEMO_CATALOG.read_text(encoding="utf-8"))
    assert demo["tenant_id"] == "demo"
    assert demo["store_id"] == "hydra"
    assert demo["backend"] == "hydra"
    assert not (ROOT / "tenants" / "demo" / "sources.yaml").exists()
    puppy = yaml.safe_load(
        (ROOT / "tenants" / "dart" / "stores" / "puppy" / "catalog.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert puppy["tenant_id"] == "dart"
    assert puppy["store_id"] == "puppy"
    assert puppy["backend"] == "puppy"


def test_dart_sources_plan_has_opendart_sample_without_secret_value() -> None:
    raw = SOURCES.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert isinstance(data, dict)
    sources = data["sources"]
    assert isinstance(sources, list) and sources
    dart = next(s for s in sources if s.get("name") == "opendart")
    assert dart["type"] == "opendart"
    assert dart["secret_ref"] == "env:DART_CRTFC_KEY"
    sample = dart["sample"]
    assert sample["corp_codes"] == ["00126380"]
    assert sample["bsns_year"] == "2025"
    assert sample["reprt_code"] == "11011"
    assert sample["apis"] == ["company", "exctvSttus"]
    assert "crtfc_key" not in raw
    assert "DART_CRTFC_KEY=" not in raw


def test_opendart_fixtures_keep_codes_as_strings() -> None:
    company = json.loads(COMPANY.read_text(encoding="utf-8"))
    executives = json.loads(EXCTV.read_text(encoding="utf-8"))
    assert company["status"] == "000"
    assert company["corp_code"] == "00100000"
    assert isinstance(company["corp_code"], str)
    assert isinstance(company["stock_code"], str)
    row = executives["list"][0]
    assert row["corp_code"] == "00100000"
    assert isinstance(row["corp_code"], str)
    assert isinstance(row["nm"], str) and row["nm"]
    assert isinstance(row["birth_ym"], str) and row["birth_ym"]


def test_opendart_ingest_fixture_loads_as_documents() -> None:
    rows = [
        json.loads(line)
        for line in INGEST.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    docs = ingest_documents(rows)
    assert [d.source_id for d in docs] == [
        "opendart:company:00100000",
        "opendart:exctv:00100000:홍길동:1970년 01월",
        "opendart:officer_of:00100000:홍길동:1970년 01월",
    ]
    org, person, rel = docs
    assert org.fields["type"] == "Organization"
    assert org.fields["ext_id"] == "00100000"
    assert person.fields["type"] == "Person"
    assert person.fields["ext_id"] == "00100000:홍길동:1970년 01월"
    assert rel.fields["rel_type"] == "OFFICER_OF"
    assert rel.fields["from_keys"] == {"ext_id": "00100000:홍길동:1970년 01월"}
    assert rel.fields["to_keys"] == {"ext_id": "00100000"}


def test_data_readme_documents_local_cache_and_gitignore() -> None:
    text = DATA_README.read_text(encoding="utf-8")
    assert "data/<source>/" in text
    assert "ingest.jsonl" in text
    assert "DART_CRTFC_KEY" in text
    ignored = subprocess.check_output(
        ["git", "check-ignore", "-v", "data/opendart/ingest.jsonl", ".env"],
        cwd=ROOT,
        text=True,
    )
    assert "data/opendart/ingest.jsonl" in ignored
    assert ".env" in ignored
    tracked = subprocess.run(
        ["git", "check-ignore", "-q", "data/README.md"],
        cwd=ROOT,
        check=False,
    )
    assert tracked.returncode == 1
