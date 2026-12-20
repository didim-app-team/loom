import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from catalog_check import build_sql, check, main, psql_input  # noqa: E402
from compiler.compile import compile_artifacts  # noqa: E402

ONT = {
    "ontology_version": "0.1.0",
    "entities": [
        {"name": "Org", "id_keys": ["ext_id"],
         "properties": [{"name": "ext_id", "type": "string", "required": True},
                        {"name": "revenue", "type": "float"}]},
        {"name": "Stmt", "id_keys": ["corp_code", "year"],
         "properties": [{"name": "corp_code", "type": "string", "required": True},
                        {"name": "year", "type": "string", "required": True},
                        {"name": "audited", "type": "bool"}]},
    ],
    "relationships": [{"name": "REPORTS", "from": "Org", "to": "Stmt", "properties": []}],
}
M = {"catalog": "primary", "schema": "s"}
CATALOG = {
    "store_id": "puppy", "tenant_id": "fixture", "backend": "puppy", "ontology_version": "0.1.0",
    "hosts": {"entities": ["Org", "Stmt"], "relationships": ["REPORTS"]},
    "sources": [{"name": "primary", "type": "postgresql", "secret_ref": "env:X"}],
    "mappings": {
        "entities": {
            "Org": {**M, "table": "org_v", "fields": {"ext_id": "code", "revenue": "rev"}},
            "Stmt": {**M, "table": "stmt_mv", "fields": {"corp_code": "corp_code", "year": "yr", "audited": "aud"}},
        },
        "relationships": {
            "REPORTS": {**M, "table": "stmt_mv", "from_fields": {"ext_id": "corp_code"},
                        "to_fields": {"corp_code": "corp_code", "year": "yr"}, "fields": {}},
        },
    },
}
SCHEMA = compile_artifacts(ONT, CATALOG)["puppy_schema"]

GOOD_COLUMNS = [
    ["s", "org_v", "code", "text"], ["s", "org_v", "rev", "double precision"],
    ["s", "stmt_mv", "corp_code", "character varying(8)"], ["s", "stmt_mv", "yr", "text"],
    ["s", "stmt_mv", "aud", "boolean"],
]


def fake(columns=GOOD_COLUMNS, org=("10", "10", "0"), stmt=("5", "5", "0"), reports=("5", "0", "0", "0")):
    def query(sql: str) -> list[list[str]]:
        if "pg_attribute" in sql:
            return [list(c) for c in columns]
        if "FROM s.stmt_mv e" in sql:
            return [list(reports)]
        if "FROM s.org_v" in sql:
            return [list(org)]
        if "FROM s.stmt_mv" in sql:
            return [list(stmt)]
        raise AssertionError(sql)
    return query


def test_sql_uses_source_columns_and_catalog_for_columns():
    sql = build_sql(SCHEMA)
    assert "SELECT count(*), count(DISTINCT (code)), count(*) FILTER (WHERE code IS NULL) FROM s.org_v;" in sql["node:Org"]
    assert "count(DISTINCT (corp_code, yr))" in sql["node:Stmt"]
    assert "FROM pg_attribute a" in sql["columns"]
    assert "('s', 'org_v')" in sql["columns"] and "('s', 'stmt_mv')" in sql["columns"]
    edge = sql["edge:REPORTS"]
    assert "(SELECT count(*) - count(DISTINCT (corp_code, yr)) FROM s.stmt_mv)" in edge
    # orphan counts as WHERE NOT EXISTS (planned as anti-join, not per-row subquery in an aggregate FILTER)
    assert "(SELECT count(*) FROM s.stmt_mv e WHERE NOT EXISTS (SELECT 1 FROM s.org_v n WHERE n.code = e.corp_code))" in edge
    assert ("(SELECT count(*) FROM s.stmt_mv e WHERE NOT EXISTS "
            "(SELECT 1 FROM s.stmt_mv n WHERE n.corp_code = e.corp_code AND n.yr = e.yr))") in edge
    assert "FILTER (WHERE NOT EXISTS" not in edge


def test_clean_store_has_no_problems():
    lines, problems = check(SCHEMA, fake())
    assert problems == []
    assert any(line.startswith("node Org") and "rows=10" in line for line in lines)
    assert any(line.startswith("edge REPORTS") and "rows=5" in line for line in lines)


def test_column_problems_missing_and_type_mismatch_ignore_length():
    cols = [c for c in GOOD_COLUMNS if c[2] != "aud"]
    cols = [["s", "org_v", "rev", "numeric"] if c[2] == "rev" else c for c in cols]
    _, problems = check(SCHEMA, fake(columns=cols))
    assert "Stmt: column s.stmt_mv.aud missing" in problems
    assert "Org: column s.org_v.rev is numeric, want DOUBLE (double precision|real)" in problems
    assert not any("corp_code" in p for p in problems)


def test_data_problems_duplicate_null_ids_duplicate_edges_and_orphans():
    _, problems = check(SCHEMA, fake(org=("10", "9", "1"), reports=("5", "2", "1", "3")))
    assert "Org: 1 duplicate id rows" in problems
    assert "Org: 1 null id rows" in problems
    assert "REPORTS: 2 duplicate edge id rows" in problems
    assert "REPORTS: 1 rows with no Org" in problems
    assert "REPORTS: 3 rows with no Stmt" in problems


def test_only_limits_types_but_keeps_column_check():
    seen: list[str] = []
    base = fake()

    def query(sql):
        seen.append(sql)
        return base(sql)

    check(SCHEMA, query, only={"Org"})
    assert any("pg_attribute" in s for s in seen)
    assert not any("stmt_mv" in s and "pg_attribute" not in s for s in seen)


def test_psql_input_forces_read_only_and_unaligned_rows():
    text = psql_input("SELECT 1;")
    assert text.index("SET default_transaction_read_only = on;") < text.index("SELECT 1;")
    assert "\\pset format unaligned" in text and "\\pset tuples_only on" in text
    assert "\\pset fieldsep '|'" in text and "\\set QUIET on" in text


def test_cli_rejects_non_puppy_store(capsys):
    root = Path(__file__).resolve().parents[3]
    with pytest.raises(SystemExit):
        main([str(root / "tenants" / "dart"), "--store", "hydra", "--psql", "true"])


def test_failed_query_names_the_check(monkeypatch):
    import catalog_check

    class Proc:
        returncode = 3
        stderr = "ERROR: canceling statement due to statement timeout"
        stdout = ""

    monkeypatch.setattr(catalog_check.subprocess, "run", lambda *a, **k: Proc())
    query = catalog_check.psql_query("psql")
    with pytest.raises(SystemExit) as e:
        catalog_check.check(SCHEMA, query, only={"Org"})
    assert "columns" in str(e.value) and "statement timeout" in str(e.value)
