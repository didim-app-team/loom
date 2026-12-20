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
    assert dm["store_id"] == "hydra" and dm["ontology_version"] == "0.4.0"
    assert dm["documents"]["12020"]["emit"][0]["entity"] == "Organization"


def test_compile_hydra_without_documents_has_no_document_mappings() -> None:
    ontology = load_ontology(ONTOLOGY)
    catalog = load_catalog(HYDRA)
    catalog = {**catalog, "mappings": {"entities": {}, "relationships": {}}}
    assert "document_mappings" not in compile_artifacts(ontology, catalog)
