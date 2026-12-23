"""hydra catalog mappings.documents → validate_document_mappings + document_mappings artifact."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from compiler.validate import validate_document_mappings, validate_store_hosts

ROOT = Path(__file__).resolve().parents[2]
ONTOLOGY = ROOT / "tenants" / "dart" / "ontology.yaml"
HYDRA = ROOT / "tenants" / "dart" / "stores" / "hydra" / "catalog.yaml"

_DOC: dict[str, Any] = {
    "title": "독립이사 선임·해임",
    "emit": [
        {"as": "org", "entity": "Organization", "set": {"ext_id": "${doc.corp_code}"}},
        {
            "as": "person",
            "each": "DSM_NM",
            "entity": "Person",
            "set": {
                "ext_id": "${doc.corp_code}:${val.DSM_NM}:${val.DSM_BTH}",
                "name": "${val.DSM_NM}",
                "sex": "${text.DSM_SEX}",
            },
        },
        {
            "each": "DSM_NM",
            "relationship": "OFFICER_OF",
            "from": "person",
            "to": "org",
            "set": {"position": "독립이사", "resigned_at": "${val.TRM_END_DT}"},
        },
    ],
}


def _ctx(doc: dict[str, Any] | None = None) -> tuple[dict, dict]:
    ontology = load_ontology(ONTOLOGY)
    catalog = deepcopy(load_catalog(HYDRA))
    catalog["mappings"] = {
        "entities": {},
        "relationships": {},
        "documents": {"12020": deepcopy(doc if doc is not None else _DOC)},
    }
    return ontology, catalog


def _bad(mutate) -> str:
    doc = deepcopy(_DOC)
    mutate(doc)
    ontology, catalog = _ctx(doc)
    with pytest.raises(ValueError) as exc:
        validate_document_mappings(ontology, catalog)
    return str(exc.value)


def test_valid_document_mapping_passes_and_hosts_check_still_passes() -> None:
    ontology, catalog = _ctx()
    validate_document_mappings(ontology, catalog)
    validate_store_hosts(ontology, catalog)


def test_no_documents_is_fine() -> None:
    ontology = load_ontology(ONTOLOGY)
    validate_document_mappings(ontology, load_catalog(HYDRA) | {"mappings": {}})


def test_entity_set_must_include_id_keys() -> None:
    msg = _bad(lambda d: d["emit"][0]["set"].pop("ext_id"))
    assert "id_keys" in msg and "ext_id" in msg


def test_set_key_must_be_ontology_property() -> None:
    msg = _bad(lambda d: d["emit"][1]["set"].update({"nope": "x"}))
    assert "nope" in msg


def test_type_must_be_hosted_by_store() -> None:
    msg = _bad(lambda d: d["emit"][0].update({"entity": "BalanceSheet", "set": {"corp_code": "x"}}))
    assert "hosts" in msg


def test_item_needs_exactly_one_of_entity_or_relationship() -> None:
    msg = _bad(lambda d: d["emit"][0].update({"relationship": "OFFICER_OF"}))
    assert "entity" in msg and "relationship" in msg


def test_relationship_endpoints_must_reference_earlier_as() -> None:
    msg = _bad(lambda d: d["emit"][2].update({"to": "ghost"}))
    assert "ghost" in msg


def test_relationship_endpoint_type_must_match() -> None:
    msg = _bad(lambda d: d["emit"][2].update({"from": "org", "to": "person"}))
    assert "OFFICER_OF" in msg


def test_unknown_interpolation_is_rejected() -> None:
    msg = _bad(lambda d: d["emit"][1]["set"].update({"name": "${doc.nothing}"}))
    assert "doc.nothing" in msg
    msg = _bad(lambda d: d["emit"][1]["set"].update({"name": "${val.lower}"}))
    assert "val.lower" in msg
    msg = _bad(lambda d: d["emit"][1]["set"].update({"name": "${bad"}))
    assert "${" in msg


def test_row_item_cannot_be_referenced_by_document_item() -> None:
    def mutate(d: dict[str, Any]) -> None:
        d["emit"].append(
            {"relationship": "OFFICER_OF", "from": "person", "to": "org", "set": {}}
        )

    assert "each" in _bad(mutate)


def test_duplicate_as_is_rejected() -> None:
    msg = _bad(lambda d: d["emit"][1].update({"as": "org"}))
    assert "duplicate" in msg


def test_doc_corp_name_interpolation_is_valid() -> None:
    ontology, catalog = _ctx()
    catalog["mappings"]["documents"]["12020"]["emit"][0]["set"]["name"] = "${doc.corp_name}"
    compile_artifacts(ontology, catalog)


def test_fallback_and_norm_doc_interpolation_are_valid() -> None:
    ontology, catalog = _ctx()
    catalog["mappings"]["documents"]["12020"]["emit"][0]["set"]["name"] = "${norm.ULST_BNUM|norm.doc.corp_name}"
    compile_artifacts(ontology, catalog)


def test_fallback_with_unknown_alternative_is_rejected() -> None:
    msg = _bad(lambda d: d["emit"][1]["set"].update({"name": "${val.A|doc.nothing}"}))
    assert "doc.nothing" in msg
    msg = _bad(lambda d: d["emit"][1]["set"].update({"name": "${val.A|}"}))
    assert "val.A|" in msg


def test_jurir_interpolation_is_valid() -> None:
    ontology, catalog = _ctx()
    catalog["mappings"]["documents"]["12020"]["emit"][0]["set"]["jurir_no"] = "${jurir.ULST_BNUM}"
    compile_artifacts(ontology, catalog)


def test_doc_acode_interpolation_is_valid() -> None:
    ontology, catalog = _ctx()
    catalog["mappings"]["documents"]["12020"]["emit"][0]["set"]["name"] = "${doc.acode}"
    compile_artifacts(ontology, catalog)


def test_when_and_ym_bizr_interpolations_are_valid() -> None:
    ontology, catalog = _ctx()
    catalog["mappings"]["documents"]["12020"]["emit"].extend(
        [
            {
                "as": "holder_p",
                "when": {"IFR_TP": ["D", "F"]},
                "entity": "Person",
                "set": {"ext_id": "${doc.corp_code}:${val.IFR_NM}:${ym.IFR_ID2}"},
            },
            {
                "as": "holder_o",
                "when": {"IFR_TP": "I"},
                "entity": "Organization",
                "set": {"ext_id": "I:${val.IFR_ID2}", "bizr_no": "${bizr.IFR_ID2}"},
            },
        ]
    )
    validate_document_mappings(ontology, catalog)


def test_invalid_when_clause_is_rejected() -> None:
    assert "when" in _bad(lambda d: d["emit"][0].update({"when": "bad"}))
    assert "when" in _bad(lambda d: d["emit"][0].update({"when": {"lower": "D"}}))
    assert "when" in _bad(lambda d: d["emit"][0].update({"when": {"IFR_TP": []}}))
    assert "when" in _bad(lambda d: d["emit"][0].update({"when": {"IFR_TP": [1]}}))


def test_compile_hydra_emits_sorted_document_mappings() -> None:
    ontology, catalog = _ctx()
    catalog["mappings"]["documents"]["00634"] = {
        "title": "t",
        "emit": [{"entity": "Organization", "set": {"ext_id": "${doc.corp_code}"}}],
    }
    out = compile_artifacts(ontology, catalog)
    dm = out["document_mappings"]
    assert list(dm["documents"]) == ["00634", "12020"]
    assert dm["store_id"] == "hydra" and dm["ontology_version"] == "0.4.1"
    assert dm["documents"]["12020"]["emit"][0]["entity"] == "Organization"


def test_compile_hydra_without_documents_has_no_document_mappings() -> None:
    ontology = load_ontology(ONTOLOGY)
    catalog = load_catalog(HYDRA)
    catalog = {**catalog, "mappings": {"entities": {}, "relationships": {}}}
    assert "document_mappings" not in compile_artifacts(ontology, catalog)


_TABLES = {
    "labels": {"J4_BG_NM": "기업집단명"},
    "tables": [
        {
            "section": "D-0-6-14-0",
            "header": ["채무보증 받은 자", "채권자"],
            "columns": {"J4_GIVER": "채무보증한 회사(소속회사)#2", "J4_AMT": "채무보증금액"},
            "skip": ["소계"],
            "amount_unit": {"columns": ["J4_AMT"], "units": {"백만원": 1000000}},
        }
    ],
}


def test_labels_and_tables_are_valid() -> None:
    ontology, catalog = _ctx({**_DOC, **deepcopy(_TABLES)})
    validate_document_mappings(ontology, catalog)
    alt = {**_DOC, **deepcopy(_TABLES)}
    alt["tables"][0]["header"] = [["채무보증 받은 자", "피보증인"], "채권자"]
    validate_document_mappings(*_ctx(alt))


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda d: d.update({"labels": {"lower": "기업집단명"}}), "labels"),
        (lambda d: d.update({"labels": {"J4_BG_NM": ""}}), "labels"),
        (lambda d: d.update({"tables": {}}), "tables"),
        (lambda d: d["tables"][0].update({"header": []}), "header"),
        (lambda d: d["tables"][0].update({"header": [[]]}), "header"),
        (lambda d: d["tables"][0].update({"header": [["채권자", ""]]}), "header"),
        (lambda d: d["tables"][0].update({"columns": {}}), "columns"),
        (lambda d: d["tables"][0].update({"columns": {"bad": "채권자"}}), "columns"),
        (lambda d: d["tables"][0].update({"columns": {"J4_AMT": "채권자#0"}}), "columns"),
        (lambda d: d["tables"][0].update({"skip": "소계"}), "skip"),
        (lambda d: d["tables"][0]["amount_unit"].update({"columns": ["J4_NOPE"]}), "amount_unit"),
        (lambda d: d["tables"][0]["amount_unit"].update({"units": {"백만원": "x"}}), "amount_unit"),
        (lambda d: d["tables"][0].update({"extra": 1}), "tables[0]"),
    ],
)
def test_invalid_labels_and_tables_are_rejected(mutate, needle: str) -> None:
    doc = {**deepcopy(_DOC), **deepcopy(_TABLES)}
    mutate(doc)
    ontology, catalog = _ctx(doc)
    with pytest.raises(ValueError) as exc:
        validate_document_mappings(ontology, catalog)
    assert needle in str(exc.value)


def test_label_alternatives_form_amount_unit_date_and_form_name_are_valid() -> None:
    doc = deepcopy(_DOC)
    doc["labels"] = {"J1_CP": ["거래상대방", "차입처"], "J1_AMT": "거래금액", "J1_DT": "이사회의결일"}
    doc["amount_unit"] = {"codes": ["J1_AMT"], "units": {"백만원": 1000000}}
    doc["emit"][1]["set"]["name"] = "${doc.form_name} ${date.J1_DT}"
    ontology, catalog = _ctx(doc)
    validate_document_mappings(ontology, catalog)


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda d: d.update({"labels": {"J1_CP": []}}), "labels"),
        (lambda d: d.update({"labels": {"J1_CP": ["거래상대방", ""]}}), "labels"),
        (lambda d: d.update({"labels": {"J1_CP": "x"}, "amount_unit": {"codes": ["J1_NOPE"], "units": {"원": 1}}}), "amount_unit"),
        (lambda d: d.update({"labels": {"J1_CP": "x"}, "amount_unit": {"codes": ["J1_CP"], "units": {}}}), "amount_unit"),
    ],
)
def test_invalid_label_alternatives_and_form_amount_unit(mutate, needle: str) -> None:
    assert needle in _bad(mutate)


def test_table_until_is_validated() -> None:
    ok = {**deepcopy(_DOC), **deepcopy(_TABLES)}
    ok["tables"][0]["until"] = ["상품ㆍ용역 거래내역"]
    validate_document_mappings(*_ctx(ok))
    bad = deepcopy(ok)
    bad["tables"][0]["until"] = "상품ㆍ용역 거래내역"
    with pytest.raises(ValueError, match="until"):
        validate_document_mappings(*_ctx(bad))


def test_table_column_alternatives_are_validated() -> None:
    ok = {**deepcopy(_DOC), **deepcopy(_TABLES)}
    ok["tables"][0]["columns"]["J4_AMT"] = ["운용자금", "조달자금#2"]
    validate_document_mappings(*_ctx(ok))
    for bad_ref in ([], ["운용자금", ""], ["운용자금#0"]):
        bad = deepcopy(ok)
        bad["tables"][0]["columns"]["J4_AMT"] = bad_ref
        with pytest.raises(ValueError, match="columns"):
            validate_document_mappings(*_ctx(bad))


_LLM = {"each": "DSM_NM", "llm": "OFFICER_OF", "from": "person", "text": "${val.DSM_SKL}", "fill": ["position", "status"], "set": {"source": "LLM:${doc.acode}"}}


def test_llm_item_is_valid() -> None:
    doc = deepcopy(_DOC)
    doc["emit"].append(deepcopy(_LLM))
    validate_document_mappings(*_ctx(doc))


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda i: i.update({"llm": "NOPE"}), "llm"),
        (lambda i: i.update({"from": "org"}), "from"),
        (lambda i: i.pop("text"), "text"),
        (lambda i: i.update({"fill": ["nope"]}), "fill"),
        (lambda i: i.update({"fill": ["source"]}), "fill"),
        (lambda i: i.update({"set": {"nope": "x"}}), "set"),
        (lambda i: i.update({"entity": "Person"}), "exactly one"),
        (lambda i: i.update({"llm": "FILED_BY", "from": "person"}), "from"),
    ],
)
def test_invalid_llm_item(mutate, needle: str) -> None:
    doc = deepcopy(_DOC)
    item = deepcopy(_LLM)
    mutate(item)
    doc["emit"].append(item)
    with pytest.raises(ValueError, match=needle):
        validate_document_mappings(*_ctx(doc))


def test_pending_review_policy_routes_evidence_review_to_pending_review() -> None:
    from compiler.artifacts import pending_review_policy

    assert pending_review_policy()["evidence_review"] == "pending_review"


def test_pair_llm_item_without_from_is_valid() -> None:
    doc = deepcopy(_DOC)
    doc["emit"].append({"llm": "ABSORBED_BY", "text": "${val.MGR_MTH}", "set": {"effective_date": "${val.MGR_DT}"}})
    validate_document_mappings(*_ctx(doc))


def test_pair_llm_item_needs_named_ext_id_from_type() -> None:
    doc = deepcopy(_DOC)
    doc["emit"].append({"llm": "FILED_BY", "text": "${val.MGR_MTH}"})
    with pytest.raises(ValueError, match="FILED_BY"):
        validate_document_mappings(*_ctx(doc))


def test_when_null_means_code_absent_is_valid() -> None:
    doc = deepcopy(_DOC)
    doc["emit"][2]["when"] = {"DSM_SKIP": None}
    validate_document_mappings(*_ctx(doc))


def test_when_pattern_conditions_are_valid() -> None:
    doc = deepcopy(_DOC)
    doc["emit"][2]["when"] = {"DSM_NM": {"re": "주식회사|\\(주\\)"}}
    validate_document_mappings(*_ctx(doc))
    doc["emit"][2]["when"] = {"DSM_NM": {"not_re": "주식회사"}}
    validate_document_mappings(*_ctx(doc))


@pytest.mark.parametrize("cond", [{"re": "("}, {"like": "x"}, {"re": "a", "not_re": "b"}, {"re": ""}])
def test_when_bad_pattern_condition_is_rejected(cond: dict[str, str]) -> None:
    doc = deepcopy(_DOC)
    doc["emit"][2]["when"] = {"DSM_NM": cond}
    with pytest.raises(ValueError, match="DSM_NM"):
        validate_document_mappings(*_ctx(doc))


def test_transposed_and_anchors_virtual_codes_are_valid() -> None:
    doc = deepcopy(_DOC)
    doc["transposed"] = {"MG_PARTY_NM": "TK_CRP", "MG_PARTY_SEC": "TK_SEC"}
    doc["anchors"] = {"MG_SURV_NM": {"each": "MG_PARTY_SEC", "from": "MG_PARTY_NM", "when": {"MG_PARTY_SEC": "M1"}}}
    validate_document_mappings(*_ctx(doc))


@pytest.mark.parametrize(
    ("patch", "needle"),
    [
        ({"transposed": {"bad_lower": "TK_CRP"}}, "transposed"),
        ({"transposed": {"MG_PARTY_NM": "bad_lower"}}, "transposed"),
        ({"transposed": {}}, "transposed"),
        ({"anchors": {"bad_lower": {"each": "DSM_NM", "from": "DSM_NM"}}}, "anchors"),
        ({"anchors": {"A_NM": {"each": "bad", "from": "DSM_NM"}}}, "anchors"),
        ({"anchors": {"A_NM": {"each": "DSM_NM", "from": "bad"}}}, "anchors"),
        ({"anchors": {"A_NM": {"each": "DSM_NM", "from": "DSM_NM", "extra": 1}}}, "anchors"),
    ],
)
def test_invalid_transposed_or_anchors_is_rejected(patch: dict[str, Any], needle: str) -> None:
    doc = deepcopy(_DOC)
    doc.update(patch)
    with pytest.raises(ValueError, match=needle):
        validate_document_mappings(*_ctx(doc))

