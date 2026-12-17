"""Open DART adapter lives under pipeline.opendart, not tenant folders."""

from __future__ import annotations

from pathlib import Path

import pipeline
from pipeline.opendart import fetch as opendart_fetch
from pipeline.opendart import pg as opendart_pg

ROOT = Path(__file__).resolve().parents[2]
PIPELINE_PKG = Path(pipeline.__file__).resolve().parent


def test_opendart_adapter_is_source_package() -> None:
    assert (PIPELINE_PKG / "opendart" / "fetch.py").is_file()
    assert (PIPELINE_PKG / "opendart" / "pg.py").is_file()
    assert not (PIPELINE_PKG / "dart_pg.py").exists()
    assert not (ROOT / "tenants" / "dart" / "dart_pg.py").exists()
    assert hasattr(opendart_fetch, "documents_from_opendart")
    assert hasattr(opendart_pg, "load_corp_profile_kubectl")
