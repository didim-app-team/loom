"""M2: Argo Workflows controller + CronWorkflow/WorkflowTemplate (server/UI off)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from pipeline.argo import (
    ARGO_CONTROLLER_NS,
    DEFAULT_CRON_SCHEDULE,
    LOOM_WORKFLOW_NS,
    PIPELINE_IMAGE,
    ArgoOrchestrationError,
    assert_controller_server_disabled,
    assert_cron_refs_template,
    assert_workflow_template_contract,
    build_argo_bundle,
    build_controller_helm_values,
    build_cron_workflow,
    build_workflow_template,
    load_deploy_argo_dir,
)
from pipeline.paths import tenant_store_path



DEPLOY_ARGO = (
    Path(__file__).resolve().parents[2] / "deploy" / "k8s" / "argo"
)


def test_controller_helm_values_disable_server_and_ui() -> None:
    values = build_controller_helm_values()
    assert_controller_server_disabled(values)
    assert values["server"]["enabled"] is False
    assert values.get("server", {}).get("ingress", {}).get("enabled", False) is False
    # No separate UI chart / enablement
    assert values.get("ui", {}).get("enabled", False) is False


def test_controller_assert_rejects_enabled_server() -> None:
    with pytest.raises(ArgoOrchestrationError, match="server"):
        assert_controller_server_disabled({"server": {"enabled": True}})


def test_tenant_store_path_layout() -> None:
    assert tenant_store_path("dart", "hydra") == "tenants/dart/stores/hydra"
    assert (
        tenant_store_path("dart", "puppy", "sources.yaml")
        == "tenants/dart/stores/puppy/sources.yaml"
    )
    assert (
        tenant_store_path("demo", "hydra", "catalog.yaml")
        == "tenants/demo/stores/hydra/catalog.yaml"
    )


def test_hydra_backend_is_rejected() -> None:
    with pytest.raises(ArgoOrchestrationError, match="backend"):
        build_workflow_template(backend="hydra")


def test_puppy_workflow_template_loads_dart_tables_only() -> None:
    wt = build_workflow_template(backend="puppy")
    assert_workflow_template_contract(wt, backend="puppy")
    params = {
        p["name"]: p
        for p in wt["spec"]["arguments"]["parameters"]
    }
    assert params["tenant_id"]["value"] == "dart"
    assert params["store_id"]["value"] == "puppy"
    templates = {t["name"]: t for t in wt["spec"]["templates"]}
    for step in (
        "corp-master",
        "fnltt-bulk",
        "stake-filings",
        "corp-profile",
        "filings",
        "documents",
        "parse-filings",
    ):
        assert step in templates
        env_names = {e["name"] for e in templates[step]["container"].get("env") or []}
        assert "PUPPY_PG_PASSWORD" in env_names
    assert templates["filings"]["container"]["command"][-1] == "pipeline.opendart.filings"
    assert templates["documents"]["container"]["command"][-1] == "pipeline.opendart.filing_docs"
    assert "--download" in templates["documents"]["container"]["args"]
    assert templates["parse-filings"]["container"]["command"][-1] == "pipeline.opendart.filing_docs"
    assert "--parse" in templates["parse-filings"]["container"]["args"]
    dag_tasks = {t["name"]: t for t in templates["stage1"]["dag"]["tasks"]}
    assert dag_tasks["documents"]["dependencies"] == ["filings"]
    assert dag_tasks["parse-filings"]["dependencies"] == ["documents"]
    for forbidden in (
        "fetch-source",
        "pre-er",
        "er-classify",
        "active-merge",
        "deploy-schema",
        "load-source",
        "graph-views",
        "reports",
    ):
        assert forbidden not in templates


def test_workflow_template_rejects_unknown_backend() -> None:
    with pytest.raises(ArgoOrchestrationError, match="backend"):
        build_workflow_template(backend="both")


def test_cron_workflow_refs_template_and_schedule() -> None:
    wt = build_workflow_template(backend="puppy")
    cron = build_cron_workflow(backend="puppy", template_name=wt["metadata"]["name"])
    assert_cron_refs_template(cron, template_name=wt["metadata"]["name"])
    assert cron["kind"] == "CronWorkflow"
    assert cron["metadata"]["namespace"] == LOOM_WORKFLOW_NS
    assert cron["spec"]["schedule"] == DEFAULT_CRON_SCHEDULE
    assert cron["spec"]["workflowSpec"]["workflowTemplateRef"]["name"] == wt["metadata"]["name"]
    cron_params = {
        p["name"]: p.get("value")
        for p in cron["spec"]["workflowSpec"]["arguments"]["parameters"]
    }
    assert "{{workflow.name}}" in str(cron_params.get("run_id", ""))
    assert cron_params.get("tenant_id") == "dart"
    assert cron_params.get("store_id") == "puppy"


def test_bundle_includes_controller_templates_and_crons() -> None:
    bundle = build_argo_bundle()
    assert bundle.controller_namespace == ARGO_CONTROLLER_NS
    assert_controller_server_disabled(bundle.controller_values)
    names = {m["metadata"]["name"] for m in bundle.manifests}
    assert "loom-puppy-stage1" in names
    assert "loom-puppy-stage1-daily" in names
    assert "loom-hydra-stage1" not in names
    assert "loom-hydra-stage1-daily" not in names


def test_deploy_argo_yaml_matches_bundle_contract() -> None:
    """Checked-in deploy/k8s/argo YAML must satisfy the same contracts."""
    assert DEPLOY_ARGO.is_dir(), f"missing {DEPLOY_ARGO}"
    loaded = load_deploy_argo_dir(DEPLOY_ARGO)
    assert_controller_server_disabled(loaded.controller_values)
    kinds = {doc["kind"] for doc in loaded.manifests}
    assert "ServiceAccount" in kinds
    sa = next(d for d in loaded.manifests if d["kind"] == "ServiceAccount")
    assert sa["metadata"]["name"] == "loom-pipeline"
    assert sa["metadata"]["namespace"] == LOOM_WORKFLOW_NS
    assert "PersistentVolumeClaim" in kinds
    pvc = next(d for d in loaded.manifests if d["kind"] == "PersistentVolumeClaim")
    assert pvc["metadata"]["name"] == "loom-stage1-work"
    puppy = next(
        d
        for d in loaded.manifests
        if d["kind"] == "WorkflowTemplate"
        and d["metadata"]["labels"]["loom.didim.app/backend"] == "puppy"
    )
    puppy_templates = {t["name"] for t in puppy["spec"]["templates"]}
    assert "fetch-source" not in puppy_templates
    assert "filings" in puppy_templates
    assert "documents" in puppy_templates
    assert "parse-filings" in puppy_templates
    assert "reports" not in puppy_templates
    assert "deploy-schema" not in puppy_templates
    puppy_params = {
        p["name"]: p.get("value")
        for p in puppy["spec"]["arguments"]["parameters"]
    }
    assert puppy_params["tenant_id"] == "dart"
    assert puppy_params["store_id"] == "puppy"
    for doc in loaded.manifests:
        kind = doc["kind"]
        if kind in {"ServiceAccount", "PersistentVolumeClaim"}:
            continue
        if kind == "WorkflowTemplate":
            backend = doc["metadata"]["labels"]["loom.didim.app/backend"]
            assert_workflow_template_contract(doc, backend=backend)
            assert doc["spec"].get("serviceAccountName") == "loom-pipeline"
        elif kind == "CronWorkflow":
            ref = doc["spec"]["workflowSpec"]["workflowTemplateRef"]["name"]
            assert_cron_refs_template(doc, template_name=ref)
        else:
            pytest.fail(f"unexpected kind in deploy argo: {kind}")
