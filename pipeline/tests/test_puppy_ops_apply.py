"""TDD tests for puppy-postgres PVC, Argo 0.4.1 pin + full Puppy collector DAG, and in-cluster --apply CLIs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from compiler.load import load_ontology
from pipeline.argo import (
    build_cron_workflow,
    build_workflow_template,
    load_deploy_argo_dir,
)

ROOT = Path(__file__).resolve().parents[2]


def test_puppy_postgres_manifest_uses_pvc_instead_of_emptydir() -> None:
    docs = list(
        yaml.safe_load_all(
            (ROOT / "deploy" / "k8s" / "base" / "puppy-postgres.yaml").read_text(encoding="utf-8")
        )
    )
    pvcs = [d for d in docs if d and d.get("kind") == "PersistentVolumeClaim"]
    assert len(pvcs) == 1
    assert pvcs[0]["metadata"]["name"] == "puppy-postgres-data"
    assert "ReadWriteOnce" in pvcs[0]["spec"]["accessModes"]

    dep = next(d for d in docs if d and d.get("kind") == "Deployment")
    vols = {v["name"]: v for v in dep["spec"]["template"]["spec"]["volumes"]}
    assert "emptyDir" not in vols["data"]
    assert vols["data"]["persistentVolumeClaim"]["claimName"] == "puppy-postgres-data"
    envs = {
        e["name"]: e.get("value")
        for e in dep["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert envs.get("PGDATA") == "/var/lib/postgresql/data/pgdata"


def test_argo_templates_and_crons_align_to_dart_ssot_ontology_version_and_puppy_dag() -> None:
    ssot_ver = str(load_ontology(ROOT / "tenants" / "dart" / "ontology.yaml")["ontology_version"])
    for backend in ("puppy",):
        wt = build_workflow_template(backend=backend)
        params = {p["name"]: p["value"] for p in wt["spec"]["arguments"]["parameters"]}
        assert params["ontology_version"] == ssot_ver
        cron = build_cron_workflow(backend=backend, template_name=wt["metadata"]["name"])
        cparams = {
            p["name"]: p["value"]
            for p in cron["spec"]["workflowSpec"]["arguments"]["parameters"]
        }
        assert cparams["ontology_version"] == ssot_ver

    puppy_wt = build_workflow_template(backend="puppy")
    dag_tasks = {t["name"]: t for t in puppy_wt["spec"]["templates"][0]["dag"]["tasks"]}
    for step in (
        "corp-master",
        "corp-profile",
        "stake-filings",
        "fnltt-bulk",
        "filings",
        "documents",
        "parse-filings",
    ):
        assert step in dag_tasks, f"missing puppy DAG task {step}"
    assert dag_tasks["filings"]["dependencies"] == ["corp-profile"]
    assert dag_tasks["documents"]["dependencies"] == ["filings"]
    assert dag_tasks["parse-filings"]["dependencies"] == ["documents"]

    loaded = load_deploy_argo_dir(ROOT / "deploy" / "k8s" / "argo")
    for doc in loaded.manifests:
        if doc["kind"] == "WorkflowTemplate":
            p = {x["name"]: x["value"] for x in doc["spec"]["arguments"]["parameters"]}
            assert p["ontology_version"] == ssot_ver
        elif doc["kind"] == "CronWorkflow":
            p = {
                x["name"]: x["value"]
                for x in doc["spec"]["workflowSpec"]["arguments"]["parameters"]
            }
            assert p["ontology_version"] == ssot_ver


def _puppy_from_deploy() -> dict[str, Any]:
    loaded = load_deploy_argo_dir(ROOT / "deploy" / "k8s" / "argo")
    return next(
        d
        for d in loaded.manifests
        if d["kind"] == "WorkflowTemplate"
        and d["metadata"]["labels"]["loom.didim.app/backend"] == "puppy"
    )


@pytest.mark.parametrize("source", ["generator", "deploy_yaml"])
def test_puppy_opendart_steps_run_one_at_a_time(source: str) -> None:
    """OpenDART는 동시 호출이 몰리면 IP를 끊는다 — OpenDART 스텝은 직렬, 개황은 1 worker."""
    wt = build_workflow_template(backend="puppy") if source == "generator" else _puppy_from_deploy()
    templates = {t["name"]: t for t in wt["spec"]["templates"]}
    deps = {t["name"]: t.get("dependencies") for t in templates["stage1"]["dag"]["tasks"]}
    assert deps["corp-master"] is None
    assert deps["fnltt-bulk"] == ["corp-master"]
    assert deps["stake-filings"] == ["fnltt-bulk"]
    assert deps["corp-profile"] == ["stake-filings"]
    assert deps["filings"] == ["corp-profile"]
    assert deps["documents"] == ["filings"]
    assert deps["parse-filings"] == ["documents"]
    args = templates["corp-profile"]["container"]["args"]
    assert args[args.index("--workers") + 1] == "1"


def test_apply_sql_dsn_handles_psql_copy_stdin_and_query_sql_dsn_booleans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import psycopg
    from pipeline.opendart.pg import apply_sql_dsn, query_sql_dsn

    executed: list[str] = []
    copied: list[tuple[str, str]] = []

    class _Copy:
        def __init__(self, stmt: str) -> None:
            self.stmt = stmt
            self.buf: list[str] = []

        def __enter__(self) -> "_Copy":
            return self

        def __exit__(self, *exc: Any) -> None:
            copied.append((self.stmt, "".join(self.buf)))

        def write(self, data: str) -> None:
            self.buf.append(data)

    class _Cursor:
        def __enter__(self) -> "_Cursor":
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

        def copy(self, stmt: str) -> _Copy:
            return _Copy(stmt)

    class _Conn:
        def __enter__(self) -> "_Conn":
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

        def cursor(self) -> _Cursor:
            return _Cursor()

        def execute(self, stmt: str) -> "_Conn":
            executed.append(stmt)
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return [(True,), (False,), ("00126380",)]

        def commit(self) -> None:
            return None

    monkeypatch.setattr(psycopg, "connect", lambda dsn, **kw: _Conn())

    script = (
        "BEGIN;\n"
        "DELETE FROM dart.major_stock WHERE corp_code = '00126380';\n"
        "COPY dart.major_stock (corp_code, rcept_no) FROM STDIN WITH (FORMAT csv);\n"
        "00126380,20261220000001\n"
        "\\.\n"
        "COMMIT;\n"
    )
    apply_sql_dsn(script, "postgresql://u:p@h/db")
    assert any("DELETE FROM dart.major_stock" in s for s in executed)
    assert len(copied) == 1
    assert copied[0][0].startswith("COPY dart.major_stock")
    assert copied[0][1] == "00126380,20261220000001\n"

    assert query_sql_dsn("SELECT 1", "postgresql://u:p@h/db") == ["t", "f", "00126380"]


def test_exec_sql_chunk_keeps_semicolons_inside_quotes_and_comments() -> None:
    from pipeline.opendart.pg import _exec_sql_chunk

    executed: list[str] = []

    class _Conn:
        def execute(self, stmt: str) -> None:
            executed.append(stmt)

    chunk = (
        "BEGIN;\n"
        "-- note; not a statement\n"
        "INSERT INTO dart.corp_master (corp_code, corp_eng_name) VALUES "
        "('00299862', 'Ansung Dyeing Co.; Ltd'), ('00000001', 'O''Brien; Inc');\n"
        'SELECT 1 AS "a;b";\n'
        "COMMIT;\n"
    )
    _exec_sql_chunk(_Conn(), chunk)
    assert executed == [
        "BEGIN",
        "-- note; not a statement\n"
        "INSERT INTO dart.corp_master (corp_code, corp_eng_name) VALUES "
        "('00299862', 'Ansung Dyeing Co.; Ltd'), ('00000001', 'O''Brien; Inc')",
        'SELECT 1 AS "a;b"',
        "COMMIT",
    ]


def test_puppy_collector_clis_accept_in_cluster_apply_and_argo_flags(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from pipeline.opendart import filing_docs, filings, fnltt, pg, stake

    applied_sql: list[str] = []
    monkeypatch.setenv("PUPPY_PG_PASSWORD", "pw")
    monkeypatch.setenv("DART_CRTFC_KEY", "test-key")
    monkeypatch.setattr(pg, "apply_sql_dsn", lambda sql, dsn: applied_sql.append(sql))
    monkeypatch.setattr(pg, "query_sql_dsn", lambda sql, dsn: [])

    class _ListGetter:
        def get_json(self, url: str, params: dict) -> dict:
            return {"status": "013", "message": "no data"}

    monkeypatch.setattr(filings, "UrllibJsonGetter", _ListGetter)

    argo_common = [
        "--run-id",
        "r1",
        "--tenant-id",
        "dart",
        "--store-id",
        "puppy",
        "--ontology-version",
        "0.4.1",
        "--source-version",
        "sv1",
        "--backend",
        "puppy",
        "--apply",
    ]
    assert filings.main([*argo_common, "--dump-dir", str(tmp_path / "filings")]) == 0
    assert any("dart.filings" in s for s in applied_sql)

    applied_sql.clear()
    monkeypatch.setattr(
        filing_docs,
        "UrllibBytesGetter",
        lambda: type("G", (), {"get_bytes": lambda self, url, params: b""})(),
    )
    assert filing_docs.main([*argo_common, "--download", "--dump-dir", str(tmp_path / "documents")]) == 0
    assert any("dart.filing_zip" in s for s in applied_sql)

    applied_sql.clear()
    assert filing_docs.main([*argo_common, "--parse", "--dump-dir", str(tmp_path / "documents")]) == 0
    assert any("dart.filing_document" in s for s in applied_sql)

    applied_sql.clear()
    assert fnltt.main([*argo_common, "--views-only"]) == 0
    assert any("fs_bs_summary" in s for s in applied_sql)

    applied_sql.clear()
    assert stake.main([*argo_common, "--dump-dir", str(tmp_path / "stake")]) == 0
    assert any("dart.major_stock" in s for s in applied_sql)

    applied_sql.clear()
    assert pg.main([*argo_common, "--corp-profile", "--dump-dir", str(tmp_path / "company")]) == 0
    assert any("dart.corp_profile" in s for s in applied_sql)
