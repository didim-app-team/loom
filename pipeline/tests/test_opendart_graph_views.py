"""dart graph views over corp_profile · exec_stock · major_stock (G4~G6 · 지분변동)."""

from __future__ import annotations

import pytest

from pipeline.opendart import graph_views
from pipeline.opendart.graph_views import VIEWS, graph_views_sql


def _view(sql: str, name: str) -> str:
    start = sql.index(f"CREATE OR REPLACE VIEW dart.{name} AS")
    return sql[start : sql.index(";\n", start)]


def test_views_created_in_dependency_order() -> None:
    sql = graph_views_sql()
    assert VIEWS == (
        "stake_report_v",
        "ceo_v",
        "person_v",
        "officer_of_v",
        "filing_v",
        "holds_stake_v",
        "person_holds_stake_v",
        "stake_event_v",
        "org_participates_v",
        "person_participates_v",
    )
    positions = [sql.index(f"CREATE OR REPLACE VIEW dart.{v} AS") for v in VIEWS]
    assert positions == sorted(positions)


def test_rebuild_drops_in_reverse_order() -> None:
    assert "DROP VIEW" not in graph_views_sql()
    sql = graph_views_sql(rebuild=True)
    drops = [sql.index(f"DROP VIEW IF EXISTS dart.{v};") for v in reversed(VIEWS)]
    assert drops == sorted(drops)
    assert drops[-1] < sql.index("CREATE OR REPLACE VIEW dart.stake_report_v AS")


def test_stake_report_unions_both_tables_and_classifies_holder() -> None:
    v = _view(graph_views_sql(), "stake_report_v")
    assert "FROM dart.major_stock" in v and "FROM dart.exec_stock" in v
    assert "'D001' AS form" in v and "'D002'" in v
    assert "stkrt::float8 AS ratio" in v
    assert "stkrt_irds::float8 AS ratio_change" in v
    assert "stkqy_irds::float8 AS amount" in v
    assert "ctr_stkrt::float8 AS contract_ratio" in v
    assert "nullif(isu_main_shrholdr, '-')" in v
    assert "regexp_replace(corp_name, '\\s', '', 'g')" in v
    assert "WHEN c.n_all = 0 THEN 'person'" in v
    assert "WHEN c.n_all = 1 OR c.n_listed = 1 THEN 'org'" in v
    assert "ELSE 'pending'" in v
    assert (
        "r.corp_code || ':' || regexp_replace(r.holder_name, '\\s', '', 'g') || ':' AS holder_person_ext_id"
    ) in v


def test_ceo_split_strips_parenthetical_tail() -> None:
    v = _view(graph_views_sql(), "ceo_v")
    assert "unnest(string_to_array(p.ceo_nm, ','))" in v
    assert "regexp_replace(x, '\\(.*?\\)', '', 'g')" in v
    assert "WHERE n.name <> ''" in v


def test_person_view_dedupes_ext_id() -> None:
    v = _view(graph_views_sql(), "person_v")
    assert "SELECT DISTINCT ON (ext_id) ext_id, name" in v
    assert "FROM dart.ceo_v" in v
    assert "WHERE holder_kind = 'person'" in v


def test_officer_view_prefers_ceo_then_latest_report() -> None:
    v = _view(graph_views_sql(), "officer_of_v")
    assert "'대표이사' AS position" in v
    assert "'corp_profile' AS source" in v
    assert "WHEN '등기임원' THEN true WHEN '비등기임원' THEN false" in v
    assert "form = 'D002' AND holder_kind = 'person' AND position IS NOT NULL" in v
    assert "nullif(btrim(isu_exctv_ofcps), '-')" in _view(graph_views_sql(), "stake_report_v")
    assert "ORDER BY person_ext_id, org_ext_id, pri, rcept_dt DESC, rcept_no DESC" in v


def test_filing_and_event_keys() -> None:
    sql = graph_views_sql()
    assert "rcept_no AS ext_id, form, rcept_dt::text AS filed_at, corp_code" in _view(sql, "filing_v")
    ev = _view(sql, "stake_event_v")
    assert "'지분변동|' || rcept_no AS ext_id" in ev
    assert "'지분변동' AS kind" in ev
    assert "rcept_dt::text AS event_date" in ev


@pytest.mark.parametrize(
    ("view", "kind", "holder"),
    [
        ("holds_stake_v", "org", "holder_corp_code"),
        ("person_holds_stake_v", "person", "holder_person_ext_id"),
    ],
)
def test_stake_edges_keep_latest_report_per_pair(view: str, kind: str, holder: str) -> None:
    v = _view(graph_views_sql(), view)
    assert f"SELECT DISTINCT ON ({holder}, corp_code)" in v
    assert f"holder_kind = '{kind}'" in v
    assert f"ORDER BY {holder}, corp_code, rcept_dt DESC, rcept_no DESC" in v
    assert "form AS canonical_source" in v
    assert "rcept_dt::text AS as_of" in v
    for col in ("reason", "contract_ratio", "holder_role"):
        assert (
            f"first_value({col}) OVER (PARTITION BY {holder}, corp_code "
            f"ORDER BY {col} IS NULL, rcept_dt DESC, rcept_no DESC) AS {col}"
        ) in v


def test_person_stake_skips_exec_rows_without_shareholder_role() -> None:
    v = _view(graph_views_sql(), "person_holds_stake_v")
    assert "(form = 'D001' OR holder_role IS NOT NULL)" in v


@pytest.mark.parametrize(
    ("view", "kind", "holder"),
    [
        ("org_participates_v", "org", "holder_corp_code"),
        ("person_participates_v", "person", "holder_person_ext_id"),
    ],
)
def test_participation_edges_are_reporter_role(view: str, kind: str, holder: str) -> None:
    v = _view(graph_views_sql(), view)
    assert f"{holder} AS holder_ext_id" in v
    assert "'지분변동|' || rcept_no AS event_ext_id" in v
    assert "'보고자' AS role" in v
    assert f"holder_kind = '{kind}'" in v


def test_main_requires_apply_and_applies_rebuild_sql(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit):
        graph_views.main([])
    applied: list[str] = []
    monkeypatch.setattr("pipeline.opendart.pg.apply_sql_kubectl", applied.append)
    assert graph_views.main(["--apply-kubectl"]) == 0
    assert applied == [graph_views_sql(rebuild=True)]
