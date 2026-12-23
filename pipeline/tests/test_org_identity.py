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


def _person(ext_id: str, name: str = "홍길동") -> dict[str, Any]:
    return {"source_id": "s", "text": "", "fields": {"type": "Person", "ext_id": ext_id, "name": name}}


def test_name_key_org_takes_the_single_known_identifier_key() -> None:
    idx = _index()
    idx.add_known([
        ("Organization", "I:114-87-05737", "㈜케이엑스에셋"),
        ("Organization", "케이엑스에셋", "케이엑스에셋"),          # 이름 키는 후보 아님
        ("Organization", "I:111-11-11111", "(주)둘다"),
        ("Organization", "W:222-22-22222", "둘다"),
        ("Organization", "1301110006296", "가나"),               # 회사개황 모호여도 그래프 키는 참조만
    ])
    rows = [_org("케이엑스에셋"), _org("둘다"), _org("에스케이하이닉스"), _org("없는회사")]
    out, stats = canonicalize_rows(rows, idx)
    assert _ids(out) == ["I:114-87-05737", "둘다", "00164779", "없는회사"]
    assert stats["resolved"] == 2 and stats["ambiguous"] == 1 and stats["unknown"] == 1


def test_ambiguous_master_name_takes_the_single_corp_code_already_in_graph() -> None:
    one = _index()
    one.add_known([("Organization", "00222222", "가나 주식회사")])
    assert _ids(canonicalize_rows([_org("가나")], one)[0]) == ["00222222"]
    both = _index()
    both.add_known([("Organization", "00222222", "가나 주식회사"), ("Organization", "00111111", "가나(주)")])
    assert _ids(canonicalize_rows([_org("가나")], both)[0]) == ["가나"]


def test_latin_acronym_reading_links_spelled_out_hangul_names() -> None:
    idx = OrgIdentityIndex.from_companies([
        {"corp_code": "00231363", "corp_name": "LG유플러스"},
        {"corp_code": "01592447", "corp_name": "에스케이온㈜"},
        {"corp_code": "00300001", "corp_name": "카카오"},
        {"corp_code": "01251416", "corp_name": "(주)비오에이"},
    ])
    idx.add_known([("Organization", "00903503", "GS에너지(주)")])
    rows = [_org("엘지유플러스"), _org("sk온"), _org("지에스에너지"), _org("kakao"), _org("에스케이"), _org("boa")]
    assert _ids(canonicalize_rows(rows, idx)[0]) == ["00231363", "01592447", "00903503", "kakao", "에스케이", "boa"]


def test_corp_code_rows_get_master_identifiers_and_typed_bizr_ignores_prefix() -> None:
    idx = OrgIdentityIndex.from_companies([{"corp_code": "00123028", "corp_name": "주식회사 보광", "jurir_no": "1812110000419", "bizr_no": "6058109450"}])
    idx.add_known([("Organization", "N:290-80-03053", "메타엑스1호조합")])
    out, _ = canonicalize_rows([_org("보광", "(주)보광"), _org("00123028", jurir_no="1111111111111"), _org("C:290-80-03053"), _org("C:999-80-00000")], idx)
    fields = [r["fields"] for r in out]
    assert (fields[0]["ext_id"], fields[0]["jurir_no"], fields[0]["bizr_no"]) == ("00123028", "1812110000419", "6058109450")
    assert fields[1]["jurir_no"] == "1111111111111"
    assert [f["ext_id"] for f in fields[2:]] == ["N:290-80-03053", "C:999-80-00000"]


def test_birthless_person_takes_the_single_same_company_person_key() -> None:
    idx = _index()
    idx.add_known([
        ("Person", "00787057:변대규:196003", "변대규"),
        ("Person", "00111111:김철수:197001", "김철수"),
        ("Person", "00111111:김철수:198002", "김철수"),
        ("Person", "01444380:임성기:197012", "임성기"),
    ])
    rows = [
        _person("00787057:변대규:", "변대규"),
        _person("00111111:김철수:", "김철수"),      # 같은 회사 동명이인 둘 → 그대로
        _person("01098792:임성기:", "임성기"),      # 다른 회사 동명인 → 그대로
        _person("00787057:변대규:196003", "변대규"),  # 생년월 있음 → 그대로
        _edge("00787057:변대규:", "00126380", frm_type="Person"),
    ]
    out, stats = canonicalize_rows(rows, idx)
    assert _ids(out) == ["00787057:변대규:196003", "00111111:김철수:", "01098792:임성기:", "00787057:변대규:196003"]
    assert out[4]["fields"]["from_keys"] == {"ext_id": "00787057:변대규:196003"}
    assert stats["person_resolved"] == 1


def test_load_known_pages_through_hydra_query() -> None:
    from pipeline.opendart.org_identity import load_known

    pages = {
        ("Organization", 0): [["I:114-87-05737", "㈜케이엑스에셋"]],
        ("Organization", 1): [],
        ("Person", 0): [["00787057:변대규:196003", "변대규"]],
        ("Person", 1): [],
    }
    seen: list[str] = []

    def query(cypher: str) -> list[list[Any]]:
        seen.append(cypher)
        label = "Organization" if ":Organization" in cypher else "Person"
        skip = int(cypher.split("SKIP ")[1].split()[0])
        return pages[(label, 1 if skip else 0)]

    assert list(load_known(query, page=1)) == [
        ("Organization", "I:114-87-05737", "㈜케이엑스에셋"),
        ("Person", "00787057:변대규:196003", "변대규"),
    ]
    assert all("ORDER BY" in c for c in seen)


def test_birthless_person_with_spacing_duplicates_of_one_birth_takes_the_unspaced_key() -> None:
    idx = _index()
    idx.add_known([("Person", "00787057:변 대 규:196003", "변 대 규"), ("Person", "00787057:변대규:196003", "변대규")])
    out, _ = canonicalize_rows([_person("00787057:변대규:", "변대규")], idx)
    assert _ids(out) == ["00787057:변대규:196003"]


def test_person_keys_get_normalized_name_segment_and_corp_code() -> None:
    rows = [
        _person("00407771:정 관 영:197208", "정 관 영"),
        _person("00104810:정현철주1):197208", "정현철주1)"),
        {**_person("00105101:구본혁(*1):197707"), "fields": {**_person("x")["fields"], "ext_id": "00105101:구본혁(*1):197707", "corp_code": "keep"}},
        _person("bad:홍길동:", "홍길동"),
        _edge("00147772:한덕희(*):197411", "00126380", frm_type="Person"),
    ]
    out, _ = canonicalize_rows(rows, _index())
    fields = [r["fields"] for r in out]
    assert _ids(out) == ["00407771:정관영:197208", "00104810:정현철:197208", "00105101:구본혁:197707", "bad:홍길동:"]
    assert [f.get("corp_code") for f in fields[:4]] == ["00407771", "00104810", "keep", None]
    assert fields[0]["name"] == "정 관 영"
    assert fields[4]["from_keys"] == {"ext_id": "00147772:한덕희:197411"}


def test_birthless_person_resolves_against_birth_keyed_rows_in_the_same_input() -> None:
    rows = [_person("01136977:김기현:", "김기현"), _person("01136977:김기현:197501", "김기현")]
    out, stats = canonicalize_rows(rows, _index())
    assert _ids(out) == ["01136977:김기현:197501", "01136977:김기현:197501"]
    assert stats["person_resolved"] == 1


def test_cli_known_ingest_adds_birth_keyed_persons_from_other_files(tmp_path: Path) -> None:
    from pipeline.opendart.org_identity import main

    other = tmp_path / "other.jsonl"
    other.write_text(json.dumps(_person("01136977:김기현:197501", "김기현"), ensure_ascii=False) + "\n", encoding="utf-8")
    ingest = tmp_path / "in.jsonl"
    ingest.write_text(json.dumps(_person("01136977:김 기현:", "김 기현"), ensure_ascii=False) + "\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    assert main(["--ingest", str(ingest), "--company-dir", str(tmp_path), "--out", str(out), "--known-ingest", str(other)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["fields"]["ext_id"] == "01136977:김기현:197501"
