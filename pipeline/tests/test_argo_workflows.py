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


def test_hydra_workflow_template_has_retry_run_id_and_steps() -> None:
    wt = build_workflow_template(backend="hydra")
    assert_workflow_template_contract(wt, backend="hydra")
    assert wt["kind"] == "WorkflowTemplate"
    assert wt["metadata"]["namespace"] == LOOM_WORKFLOW_NS
    params = {
        p["name"]: p
        for p in wt["spec"]["arguments"]["parameters"]
    }
    assert "run_id" in params
    assert "tenant_id" in params
    assert params["tenant_id"]["value"] == "demo"
    assert wt["spec"].get("serviceAccountName") == "loom-pipeline"
    assert "ontology_version" in params
    assert "source_version" in params
    templates = {t["name"]: t for t in wt["spec"]["templates"]}
    assert "stage1" in templates
    assert "pre-er" in templates
    assert "embed-index" in templates
    assert "er-classify" in templates
    for step_name in ("pre-er", "embed-index", "er-classify"):
        retry = templates[step_name]["retryStrategy"]
        assert retry["limit"] >= 1
        assert "python" in " ".join(templates[step_name]["container"]["command"]).lower() or \
            "python" in " ".join(templates[step_name]["container"].get("args", [])).lower() or \
            PIPELINE_IMAGE in templates[step_name]["container"]["image"]


def test_puppy_workflow_template_schema_deploy_only() -> None:
    wt = build_workflow_template(backend="puppy")
    assert_workflow_template_contract(wt, backend="puppy")
    templates = {t["name"]: t for t in wt["spec"]["templates"]}
    assert "deploy-schema" in templates
    assert "pre-er" not in templates
    assert "er-classify" not in templates


def test_workflow_template_rejects_unknown_backend() -> None:
    with pytest.raises(ArgoOrchestrationError, match="backend"):
        build_workflow_template(backend="both")


def test_cron_workflow_refs_template_and_schedule() -> None:
    wt = build_workflow_template(backend="hydra")
    cron = build_cron_workflow(backend="hydra", template_name=wt["metadata"]["name"])
    assert_cron_refs_template(cron, template_name=wt["metadata"]["name"])
    assert cron["kind"] == "CronWorkflow"
    assert cron["metadata"]["namespace"] == LOOM_WORKFLOW_NS
    assert cron["spec"]["schedule"] == DEFAULT_CRON_SCHEDULE
    assert cron["spec"]["workflowSpec"]["workflowTemplateRef"]["name"] == wt["metadata"]["name"]
    # Cron injects run_id from workflow name for idempotent MERGE correlation
    cron_params = {
        p["name"]: p.get("value")
        for p in cron["spec"]["workflowSpec"]["arguments"]["parameters"]
    }
    assert "{{workflow.name}}" in str(cron_params.get("run_id", ""))


def test_bundle_includes_controller_templates_and_crons() -> None:
    bundle = build_argo_bundle()
    assert bundle.controller_namespace == ARGO_CONTROLLER_NS
    assert_controller_server_disabled(bundle.controller_values)
    names = {m["metadata"]["name"] for m in bundle.manifests}
    assert "loom-hydra-stage1" in names
    assert "loom-puppy-stage1" in names
    assert "loom-hydra-stage1-daily" in names
    assert "loom-puppy-stage1-daily" in names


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
    for doc in loaded.manifests:
        kind = doc["kind"]
        if kind == "ServiceAccount":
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
