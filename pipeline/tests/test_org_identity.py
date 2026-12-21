"""H4-2: Organization 키를 corp_code로 통일 (회사개황 기반, 결정적)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pipeline.opendart.org_identity import OrgIdentityIndex, canonicalize_rows

COMPANIES = [
    {"corp_code": "00126380", "corp_name": "삼성전자(주)", "stock_name": "삼성전자", "jurir_no": "1301110006246", "bizr_no": "1248100998"},
    {"corp_code": "00164779", "corp_name": "에스케이하이닉스(주)", "stock_name": "SK하이닉스", "jurir_no": "1301110006296", "bizr_no": "1288100990"},
    {"corp_code": "00111111", "corp_name": "가나(주)", "stock_name": "가나", "jurir_no": "1101110000001", "bizr_no": "1000000001"},
    {"corp_code": "00222222", "corp_name": "가나 주식회사", "stock_name": "", "jurir_no": "1101110000002", "bizr_no": "1000000002"},
]


def _index() -> OrgIdentityIndex:
    return OrgIdentityIndex.from_companies(COMPANIES)


def _org(ext_id: str, name: str = "x", **extra: Any) -> dict[str, Any]:
    return {"source_id": "s", "text": "", "fields": {"type": "Organization", "ext_id": ext_id, "name": name, **extra}}


def _edge(frm: str, to: str, frm_type: str = "Organization") -> dict[str, Any]:
    return {
        "source_id": "s",
        "text": "",
        "fields": {"rel_type": "MEMBER_OF_GROUP", "from_type": frm_type, "to_type": "Organization", "from_keys": {"ext_id": frm}, "to_keys": {"ext_id": to}},
    }


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [r["fields"]["ext_id"] for r in rows if "ext_id" in r["fields"]]


def test_each_key_kind_resolves_to_corp_code() -> None:
    rows = [
        _org("1301110006246"),            # 법인등록번호
        _org("I:128-81-00990"),           # 구분:사업자번호
        _org("에스케이하이닉스"),          # 정규화 이름(법인 표기 제거)
        _org("00126380"),                 # 이미 corp_code
    ]
    out, stats = canonicalize_rows(rows, _index())
    assert _ids(out) == ["00126380", "00164779", "00164779", "00126380"]
    assert stats["resolved"] == 3 and stats["unchanged"] == 1


def test_properties_beat_the_key_and_ambiguous_or_unknown_stay() -> None:
    rows = [
        _org("삼성", jurir_no="1301110006246"),   # 속성 jurir_no 우선
        _org("가나"),                              # 이름이 두 corp_code → 그대로
        _org("없는회사"),                          # 모름 → 그대로
        _org("W:999-99-99999"),                    # 모르는 사업자번호 → 그대로
    ]
    out, stats = canonicalize_rows(rows, _index())
    assert _ids(out) == ["00126380", "가나", "없는회사", "W:999-99-99999"]
    assert stats["ambiguous"] == 1 and stats["unknown"] == 2


def test_relationship_endpoints_follow_and_non_org_ends_are_untouched() -> None:
    rows = [_edge("1301110006246", "I:128-81-00990"), _edge("p1:홍길동:197001", "1301110006246", frm_type="Person")]
    out, _ = canonicalize_rows(rows, _index())
    assert out[0]["fields"]["from_keys"] == {"ext_id": "00126380"} and out[0]["fields"]["to_keys"] == {"ext_id": "00164779"}
    assert out[1]["fields"]["from_keys"] == {"ext_id": "p1:홍길동:197001"} and out[1]["fields"]["to_keys"] == {"ext_id": "00126380"}


def test_input_rows_are_not_mutated() -> None:
    rows = [_org("1301110006246")]
    canonicalize_rows(rows, _index())
    assert rows[0]["fields"]["ext_id"] == "1301110006246"


def test_index_loads_company_json_dir_skipping_error_files(tmp_path: Path) -> None:
    for i, c in enumerate(COMPANIES[:2]):
        (tmp_path / f"{c['corp_code']}.json").write_text(json.dumps({"status": "000", **c}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "bad.json").write_text(json.dumps({"status": "013", "message": "no data"}), encoding="utf-8")
    out, stats = canonicalize_rows([_org("1301110006296")], OrgIdentityIndex.from_company_dir(tmp_path))
    assert _ids(out) == ["00164779"] and stats["resolved"] == 1
