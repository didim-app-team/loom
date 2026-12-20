"""Open DART list.json + document.xml → ingest text rows (no live network)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any, Mapping

import pytest

from pipeline.fetch_source import FetchSourceError, run_fetch_source
from pipeline.opendart.documents import (
    OpenDartQuotaError,
    document_text_from_zip,
    fetch_document_rows,
    fetch_filing_list,
)

SECRET = "test-dart-key-not-real"


def _zip(name: str, body: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, body)
        zf.writestr("attach.pdf", "ignored")
    return buf.getvalue()


def _row(rcept_no: str, corp_code: str = "00126380") -> dict[str, str]:
    return {
        "corp_code": corp_code,
        "corp_name": "삼성전자",
        "stock_code": "005930",
        "report_nm": "임원ㆍ주요주주특정증권등소유상황보고서",
        "rcept_no": rcept_no,
        "rcept_dt": "20261217",
    }


class _FakeList:
    """list.json pages keyed by (corp_cls, pblntf_detail_ty, page_no)."""

    def __init__(self, pages: Mapping[tuple[str, str, str], dict[str, Any]]) -> None:
        self.pages = pages
        self.calls: list[dict[str, str]] = []

    def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]:
        assert url.endswith("/list.json")
        self.calls.append(dict(params))
        key = (params.get("corp_cls", ""), params.get("pblntf_detail_ty", ""), params["page_no"])
        return dict(self.pages.get(key, {"status": "013", "message": "empty"}))


def test_fetch_filing_list_paginates_and_dumps(tmp_path: Path) -> None:
    getter = _FakeList(
        {
            ("Y", "D002", "1"): {
                "status": "000", "total_page": 2, "list": [_row("20261217000001")],
            },
            ("Y", "D002", "2"): {
                "status": "000", "total_page": 2, "list": [_row("20261217000002")],
            },
        }
    )
    rows = fetch_filing_list(
        getter,
        secret=SECRET,
        bgn_de="20261217",
        end_de="20261217",
        corp_cls=["Y"],
        pblntf_detail_ty=["D002"],
        dump_dir=tmp_path,
    )
    assert [r["rcept_no"] for r in rows] == ["20261217000001", "20261217000002"]
    assert all(c["bgn_de"] == "20261217" and c["page_count"] == "100" for c in getter.calls)
    assert (tmp_path / "list_Y_D002_20261217_20261217_p1.json").is_file()

    # 재실행 시 캐시된 list_*.json을 재사용하여 API 호출 없이 같은 행을 돌려준다.
    again = _FakeList({})
    rows2 = fetch_filing_list(
        again,
        secret=SECRET,
        bgn_de="20261217",
        end_de="20261217",
        corp_cls=["Y"],
        pblntf_detail_ty=["D002"],
        dump_dir=tmp_path,
    )
    assert again.calls == []
    assert [r["rcept_no"] for r in rows2] == ["20261217000001", "20261217000002"]


def test_fetch_filing_list_dedups_and_treats_013_as_empty(tmp_path: Path) -> None:
    getter = _FakeList(
        {
            ("Y", "D002", "1"): {"status": "000", "total_page": 1, "list": [_row("1")]},
            ("K", "D002", "1"): {"status": "000", "total_page": 1, "list": [_row("1")]},
        }
    )
    rows = fetch_filing_list(
        getter, secret=SECRET, bgn_de="20261217", end_de="20261217",
        corp_cls=["Y", "K", "N"], pblntf_detail_ty=["D002"], dump_dir=tmp_path,
    )
    assert [r["rcept_no"] for r in rows] == ["1"]


def test_fetch_filing_list_quota_020_raises(tmp_path: Path) -> None:
    getter = _FakeList({("Y", "", "1"): {"status": "020", "message": "limit"}})
    with pytest.raises(OpenDartQuotaError):
        fetch_filing_list(
            getter, secret=SECRET, bgn_de="20261217", end_de="20261217",
            corp_cls=["Y"], pblntf_detail_ty=[], dump_dir=tmp_path,
        )


def test_document_text_from_zip_prefers_rcept_member_and_strips_tags() -> None:
    body = "<DOCUMENT><P>임원 &amp; 주요주주</P><TABLE><TD>홍길동</TD> <TD>1,000</TD></TABLE></DOCUMENT>"
    data = _zip("20261217000001.xml", body)
    assert document_text_from_zip(data, "20261217000001") == "임원 & 주요주주 홍길동 1,000"


def test_document_text_from_zip_without_xml_is_empty() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.pdf", "x")
    assert document_text_from_zip(buf.getvalue(), "1") == ""


class _FakeBytes:
    def __init__(self, blobs: Mapping[str, bytes]) -> None:
        self.blobs = blobs
        self.calls: list[str] = []

    def get_bytes(self, url: str, params: Mapping[str, str]) -> bytes:
        assert url.endswith("/document.xml")
        self.calls.append(params["rcept_no"])
        return self.blobs[params["rcept_no"]]


def test_fetch_document_rows_builds_ingest_and_resumes(tmp_path: Path) -> None:
    rows = [_row("20261217000001"), _row("20261217000002")]
    blobs = {r["rcept_no"]: _zip(f"{r['rcept_no']}.xml", f"<P>본문 {r['rcept_no']}</P>") for r in rows}
    getter = _FakeBytes(blobs)
    docs = fetch_document_rows(rows, getter, secret=SECRET, dump_dir=tmp_path)
    assert getter.calls == ["20261217000001", "20261217000002"]
    assert docs[0] == {
        "source_id": "opendart:document:20261217000001",
        "text": "본문 20261217000001",
        "fields": {
            "corp_code": "00126380",
            "rcept_no": "20261217000001",
            "report_nm": "임원ㆍ주요주주특정증권등소유상황보고서",
        },
    }
    again = _FakeBytes({})
    docs2 = fetch_document_rows(rows, again, secret=SECRET, dump_dir=tmp_path)
    assert again.calls == []
    assert [d["source_id"] for d in docs2] == [d["source_id"] for d in docs]


def test_fetch_document_rows_quota_stops_and_keeps_progress(tmp_path: Path) -> None:
    rows = [_row("20261217000001"), _row("20261217000002")]
    quota = json.dumps({"status": "020", "message": "limit"}).encode()

    class _Getter:
        calls: list[str] = []

        def get_bytes(self, url: str, params: Mapping[str, str]) -> bytes:
            self.calls.append(params["rcept_no"])
            if params["rcept_no"] == "20261217000002":
                return quota
            return _zip("a.xml", "<P>ok</P>")

    docs = fetch_document_rows(rows, _Getter(), secret=SECRET, dump_dir=tmp_path)
    assert [d["fields"]["rcept_no"] for d in docs] == ["20261217000001"]
    assert (tmp_path / "20261217000001.zip").is_file()
    assert not (tmp_path / "20261217000002.zip").exists()


def test_fetch_document_rows_non_quota_error_status_skips_row(tmp_path: Path) -> None:
    class _Getter:
        def get_bytes(self, url: str, params: Mapping[str, str]) -> bytes:
            return json.dumps({"status": "014", "message": "no file"}).encode()

    assert fetch_document_rows([_row("1")], _Getter(), secret=SECRET, dump_dir=tmp_path) == []


def test_fetch_document_rows_limit(tmp_path: Path) -> None:
    rows = [_row(str(i)) for i in range(3)]
    getter = _FakeBytes({r["rcept_no"]: _zip("a.xml", "<P>x</P>") for r in rows})
    docs = fetch_document_rows(rows, getter, secret=SECRET, dump_dir=tmp_path, limit=2)
    assert len(docs) == 2 and len(getter.calls) == 2


def test_run_fetch_source_appends_document_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", SECRET)
    sources = tmp_path / "sources.yaml"
    sources.write_text(
        """
sources:
  - name: opendart
    type: opendart
    secret_ref: env:DART_CRTFC_KEY
    sample:
      corp_codes: []
      apis: []
    documents:
      bgn_de: "20261217"
      end_de: "20261217"
      corp_cls: [Y]
      pblntf_detail_ty: [D002]
      limit: 5
""",
        encoding="utf-8",
    )
    rows = [_row("20261217000001")]
    lister = _FakeList({("Y", "D002", "1"): {"status": "000", "total_page": 1, "list": rows}})
    bytes_getter = _FakeBytes({"20261217000001": _zip("20261217000001.xml", "<P>본문</P>")})
    result = run_fetch_source(
        sources_path=sources,
        out_dir=tmp_path / "out",
        getter=lister,
        bytes_getter=bytes_getter,
        fetched_at="2026-12-20T00:00:00Z",
    )
    assert result.document_count == 1
    line = json.loads(result.ingest_path.read_text(encoding="utf-8").splitlines()[0])
    assert line["source_id"] == "opendart:document:20261217000001"
    assert (tmp_path / "out" / "raw" / "document" / "20261217000001.zip").is_file()


def test_run_fetch_source_documents_require_dates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", SECRET)
    sources = tmp_path / "sources.yaml"
    sources.write_text(
        """
sources:
  - name: opendart
    type: opendart
    secret_ref: env:DART_CRTFC_KEY
    sample: {corp_codes: [], apis: []}
    documents: {corp_cls: [Y]}
""",
        encoding="utf-8",
    )
    with pytest.raises(FetchSourceError, match="bgn_de"):
        run_fetch_source(sources_path=sources, out_dir=tmp_path / "out", getter=_FakeList({}))
