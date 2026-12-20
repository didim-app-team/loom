"""dart stores/puppy catalog compiles to Puppy schema on postgres schema dart."""

from __future__ import annotations

from pathlib import Path

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tenants" / "dart" / "ontology.yaml"
CATALOG = ROOT / "tenants" / "dart" / "stores" / "puppy" / "catalog.yaml"


def test_dart_puppy_schema_points_at_dart_tables() -> None:
    schema = compile_artifacts(load_ontology(PILOT), load_catalog(CATALOG))["puppy_schema"]
    assert schema["store_id"] == "puppy"
    assert schema["tenant_id"] == "dart"
    assert schema["backend"] == "puppy"
    org = next(n for n in schema["node"] if n["label"] == "Organization")
    eds = org["dataSourceGroup"]["externalDataSource"]
    assert eds["schema"] == "dart"
    assert eds["table"] == "organization_v"
    assert {f["targetFieldName"] for f in eds["mappedField"]} == {
        "ext_id", "name", "org_kind", "address", "established",
        "stock_code", "jurir_no", "bizr_no", "induty_code", "acc_mt",
    }
    person = next(n for n in schema["node"] if n["label"] == "Person")
    assert person["dataSourceGroup"]["externalDataSource"]["table"] == "person_v"
    edge = next(e for e in schema["edge"] if e["label"] == "OFFICER_OF")
    eeds = edge["dataSourceGroup"]["externalDataSource"]
    assert eeds["schema"] == "dart"
    assert eeds["table"] == "officer_of_v"
    assert {"name": "registered", "type": "BOOLEAN"} in edge["attribute"]
    assert edge["fromKey"] == [{"name": "person_ext_id", "type": "STRING"}]
    assert edge["toKey"] == [{"name": "org_ext_id", "type": "STRING"}]


def test_dart_puppy_hosts_financial_statements_and_lines() -> None:
    schema = compile_artifacts(load_ontology(PILOT), load_catalog(CATALOG))["puppy_schema"]
    nodes = {n["label"]: n for n in schema["node"]}
    edges = {e["label"]: e for e in schema["edge"]}
    for label, table in [
        ("BalanceSheet", "fs_bs_summary"),
        ("IncomeStatement", "fs_is_summary"),
        ("CashFlow", "fs_cf_summary"),
        ("BalanceSheetLine", "fs_bs_line"),
        ("IncomeStatementLine", "fs_is_line"),
        ("CashFlowLine", "fs_cf_line"),
    ]:
        assert nodes[label]["dataSourceGroup"]["externalDataSource"]["table"] == table
    assert [k["name"] for k in nodes["BalanceSheet"]["id"]] == [
        "corp_code",
        "year",
        "report_code",
        "fs_div",
    ]
    assert edges["REPORTS_BALANCE_SHEET"]["toNodeLabel"] == "BalanceSheet"
    assert [k["name"] for k in edges["REPORTS_BALANCE_SHEET"]["fromKey"]] == ["corp_code"]
    has_line = edges["HAS_BS_LINE"]
    assert has_line["dataSourceGroup"]["externalDataSource"]["table"] == "fs_bs_line"
    assert [k["name"] for k in has_line["fromKey"]] == [
        "corp_code",
        "bsns_year",
        "reprt_code",
        "fs_div",
    ]
    assert [k["name"] for k in has_line["toKey"]] == ["ext_id"]


def test_dart_puppy_hosts_stake_filings_and_events() -> None:
    schema = compile_artifacts(load_ontology(PILOT), load_catalog(CATALOG))["puppy_schema"]
    nodes = {n["label"]: n for n in schema["node"]}
    edges = {e["label"]: e for e in schema["edge"]}
    assert nodes["Filing"]["dataSourceGroup"]["externalDataSource"]["table"] == "filing_v"
    assert nodes["CorporateEvent"]["dataSourceGroup"]["externalDataSource"]["table"] == "stake_event_v"
    for label, table, frm, to in [
        ("FILED_BY", "filing_v", "ext_id", "corp_code"),
        ("DISCLOSES", "stake_event_v", "rcept_no", "ext_id"),
        ("HOLDS_STAKE", "holds_stake_v", "holder_ext_id", "org_ext_id"),
        ("PERSON_HOLDS_STAKE", "person_holds_stake_v", "holder_ext_id", "org_ext_id"),
        ("ORG_PARTICIPATES_IN", "org_participates_v", "holder_ext_id", "event_ext_id"),
        ("PERSON_PARTICIPATES_IN", "person_participates_v", "holder_ext_id", "event_ext_id"),
    ]:
        e = edges[label]
        assert e["dataSourceGroup"]["externalDataSource"]["table"] == table
        assert [k["name"] for k in e["fromKey"]] == [frm]
        assert [k["name"] for k in e["toKey"]] == [to]
    stake_attrs = {a["name"] for a in edges["PERSON_HOLDS_STAKE"]["attribute"]}
    assert {"ratio", "as_of", "holder_role", "reason", "contract_ratio", "canonical_source"} <= stake_attrs
