"""dart graph views over corp_profile · exec_stock · major_stock (G4~G6 · 지분변동).

Plan: tenants/dart/stores/puppy/docs/graph-views.md
"""

from __future__ import annotations

import argparse
from typing import Sequence

_ORGANIZATION = r"""
SELECT m.corp_code AS ext_id, btrim(m.corp_name) AS name,
  CASE p.corp_cls WHEN 'Y' THEN '유가증권' WHEN 'K' THEN '코스닥' WHEN 'N' THEN '코넥스' WHEN 'E' THEN '기타' END AS org_kind,
  nullif(btrim(p.adres), '') AS address,
  CASE WHEN p.est_dt ~ '^[0-9]{8}$'
       THEN substr(p.est_dt, 1, 4) || '-' || substr(p.est_dt, 5, 2) || '-' || substr(p.est_dt, 7, 2) END AS established,
  nullif(btrim(m.stock_code), '') AS stock_code,
  CASE WHEN p.jurir_no ~ '^[0-9]{13}$' AND p.jurir_no <> '0000000000000' THEN p.jurir_no END AS jurir_no,
  CASE WHEN p.bizr_no ~ '^[0-9]{10}$' THEN p.bizr_no END AS bizr_no,
  nullif(btrim(p.induty_code), '') AS induty_code,
  CASE WHEN p.acc_mt ~ '^(0[1-9]|1[0-2])$' THEN p.acc_mt END AS acc_mt
FROM dart.corp_master m LEFT JOIN dart.corp_profile p USING (corp_code)
"""

_STAKE_REPORT = r"""
WITH r AS (
  SELECT rcept_no, rcept_dt, corp_code, btrim(repror) AS holder_name, 'D001' AS form,
         stkrt::float8 AS ratio, stkrt_irds::float8 AS ratio_change, stkqy_irds::float8 AS amount,
         nullif(btrim(report_resn), '') AS reason, ctr_stkrt::float8 AS contract_ratio,
         NULL::text AS holder_role, NULL::text AS position, NULL::text AS registered
  FROM dart.major_stock
  UNION ALL
  SELECT rcept_no, rcept_dt, corp_code, btrim(repror), 'D002',
         sp_stock_lmp_rate::float8, sp_stock_lmp_irds_rate::float8, sp_stock_lmp_irds_cnt::float8,
         NULL, NULL, nullif(isu_main_shrholdr, '-'), nullif(btrim(isu_exctv_ofcps), '-'), isu_exctv_rgist_at
  FROM dart.exec_stock
), m AS (
  SELECT regexp_replace(corp_name, '\s', '', 'g') AS name_key, corp_code, stock_code <> '' AS listed
  FROM dart.corp_master
), c AS (
  SELECT r.rcept_no, count(m.corp_code) AS n_all, count(m.corp_code) FILTER (WHERE m.listed) AS n_listed,
         min(m.corp_code) AS any_code, min(m.corp_code) FILTER (WHERE m.listed) AS listed_code
  FROM r LEFT JOIN m ON m.name_key = regexp_replace(r.holder_name, '\s', '', 'g')
  GROUP BY r.rcept_no
)
SELECT r.*,
  CASE WHEN c.n_all = 0 THEN 'person'
       WHEN c.n_all = 1 OR c.n_listed = 1 THEN 'org'
       ELSE 'pending' END AS holder_kind,
  CASE WHEN c.n_all = 1 THEN c.any_code WHEN c.n_listed = 1 THEN c.listed_code END AS holder_corp_code,
  r.corp_code || ':' || regexp_replace(r.holder_name, '\s', '', 'g') || ':' AS holder_person_ext_id
FROM r JOIN c USING (rcept_no)
"""

_CEO = r"""
SELECT DISTINCT p.corp_code, n.name,
       p.corp_code || ':' || regexp_replace(n.name, '\s', '', 'g') || ':' AS person_ext_id
FROM dart.corp_profile p,
     LATERAL (SELECT btrim(regexp_replace(x, '\(.*?\)', '', 'g')) AS name
              FROM unnest(string_to_array(p.ceo_nm, ',')) AS x) n
WHERE n.name <> ''
"""

_PERSON = """
SELECT DISTINCT ON (ext_id) ext_id, name FROM (
  SELECT person_ext_id AS ext_id, name FROM dart.ceo_v
  UNION ALL
  SELECT holder_person_ext_id, holder_name FROM dart.stake_report_v WHERE holder_kind = 'person'
) s
ORDER BY ext_id, name
"""

_OFFICER_OF = """
SELECT person_ext_id, org_ext_id, position, registered, source FROM (
  SELECT DISTINCT ON (person_ext_id, org_ext_id) * FROM (
    SELECT person_ext_id, corp_code AS org_ext_id, '대표이사' AS position, NULL::boolean AS registered,
           'corp_profile' AS source, 0 AS pri, NULL::date AS rcept_dt, '' AS rcept_no
    FROM dart.ceo_v
    UNION ALL
    SELECT holder_person_ext_id, corp_code, position,
           CASE registered WHEN '등기임원' THEN true WHEN '비등기임원' THEN false END,
           'D002', 1, rcept_dt, rcept_no
    FROM dart.stake_report_v
    WHERE form = 'D002' AND holder_kind = 'person' AND position IS NOT NULL
  ) s
  ORDER BY person_ext_id, org_ext_id, pri, rcept_dt DESC, rcept_no DESC
) o
"""

_FILING = """
SELECT rcept_no AS ext_id, form, rcept_dt::text AS filed_at, corp_code FROM dart.stake_report_v
"""

_STAKE_EDGE = """
SELECT DISTINCT ON ({holder}, corp_code)
       {holder} AS holder_ext_id, corp_code AS org_ext_id, ratio, rcept_dt::text AS as_of,
       {latest_reason}, {latest_contract_ratio}, {latest_holder_role}, form AS canonical_source
FROM dart.stake_report_v
WHERE holder_kind = '{kind}'{extra}
ORDER BY {holder}, corp_code, rcept_dt DESC, rcept_no DESC
"""

_STAKE_EVENT = """
SELECT '지분변동|' || rcept_no AS ext_id, '지분변동 ' || holder_name AS name, '지분변동' AS kind,
       rcept_dt::text AS event_date, amount, rcept_no
FROM dart.stake_report_v
"""

_PARTICIPATES = """
SELECT {holder} AS holder_ext_id, '지분변동|' || rcept_no AS event_ext_id, '보고자' AS role,
       ratio, ratio_change
FROM dart.stake_report_v
WHERE holder_kind = '{kind}'
"""

def _stake_edge(holder: str, kind: str, extra: str = "") -> str:
    latest = {
        f"latest_{col}": (
            f"first_value({col}) OVER (PARTITION BY {holder}, corp_code "
            f"ORDER BY {col} IS NULL, rcept_dt DESC, rcept_no DESC) AS {col}"
        )
        for col in ("reason", "contract_ratio", "holder_role")
    }
    return _STAKE_EDGE.format(holder=holder, kind=kind, extra=extra, **latest)


_BODIES: dict[str, str] = {
    "organization_v": _ORGANIZATION,
    "stake_report_v": _STAKE_REPORT,
    "ceo_v": _CEO,
    "person_v": _PERSON,
    "officer_of_v": _OFFICER_OF,
    "filing_v": _FILING,
    "holds_stake_v": _stake_edge("holder_corp_code", "org"),
    "person_holds_stake_v": _stake_edge(
        "holder_person_ext_id", "person", " AND (form = 'D001' OR holder_role IS NOT NULL)"
    ),
    "stake_event_v": _STAKE_EVENT,
    "org_participates_v": _PARTICIPATES.format(holder="holder_corp_code", kind="org"),
    "person_participates_v": _PARTICIPATES.format(holder="holder_person_ext_id", kind="person"),
}
VIEWS: tuple[str, ...] = tuple(_BODIES)


def graph_views_sql(*, rebuild: bool = False) -> str:
    parts = ["BEGIN;"]
    if rebuild:
        parts += [f"DROP VIEW IF EXISTS dart.{v};" for v in reversed(VIEWS)]
    parts += [f"CREATE OR REPLACE VIEW dart.{v} AS{body.rstrip()};" for v, body in _BODIES.items()]
    parts.append("COMMIT;")
    return "\n".join(parts) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    from pipeline.opendart import pg

    parser = argparse.ArgumentParser(description="Create dart graph views (G4~G6 · 지분변동)")
    parser.add_argument("--apply-kubectl", action="store_true")
    pg.add_stage1_pg_args(parser)
    args = parser.parse_args(argv)
    executors = pg.resolve_pg_executors(
        apply_kubectl=args.apply_kubectl, apply=args.apply, dsn=args.dsn
    )
    if executors is None:
        parser.error("--apply-kubectl, --apply, or --dsn is required")
    apply_fn, _ = executors
    apply_fn(graph_views_sql(rebuild=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
