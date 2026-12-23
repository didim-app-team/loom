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
    assert params["tenant_id"]["value"] == "dart"
    assert "store_id" in params
    assert params["store_id"]["value"] == "hydra"
    assert wt["spec"].get("serviceAccountName") == "loom-pipeline"
    assert "ontology_version" in params
    assert "source_version" in params
    templates = {t["name"]: t for t in wt["spec"]["templates"]}
    assert "stage1" in templates
    assert "fetch-source" in templates
    assert "pre-er" in templates
    assert "embed-index" in templates
    assert "er-classify" in templates
    dag_tasks = {t["name"]: t for t in templates["stage1"]["dag"]["tasks"]}
    assert dag_tasks["pre-er"]["dependencies"] == ["fetch-source"]
    assert "dependencies" not in dag_tasks["fetch-source"]
    fetch = templates["fetch-source"]
    assert fetch["container"]["command"][-1] == "pipeline.fetch_source"
    fetch_args = fetch["container"]["args"]
    assert "--store-id" in fetch_args
    assert "{{inputs.parameters.store_id}}" in fetch_args
    env_names = {e["name"] for e in fetch["container"].get("env") or []}
    assert "DART_CRTFC_KEY" in env_names
    secret_env = next(e for e in fetch["container"]["env"] if e["name"] == "DART_CRTFC_KEY")
    assert secret_env["valueFrom"]["secretKeyRef"]["name"] == "loom-opendart"
    mounts = fetch["container"].get("volumeMounts") or []
    assert any(m.get("mountPath") == "/work" for m in mounts)
    outputs = (fetch.get("outputs") or {}).get("parameters") or []
    assert any(p["name"] == "source_version" for p in outputs)
    pre_er_args = dag_tasks["pre-er"]["arguments"]["parameters"]
    source_param = next(p for p in pre_er_args if p["name"] == "source_version")
    assert source_param["value"] == "{{tasks.fetch-source.outputs.parameters.source_version}}"
    assert any(p["name"] == "store_id" for p in pre_er_args)
    for step_name in ("fetch-source", "pre-er", "embed-index", "er-classify"):
        retry = templates[step_name]["retryStrategy"]
        assert retry["limit"] >= 1
        assert "python" in " ".join(templates[step_name]["container"]["command"]).lower() or \
            "python" in " ".join(templates[step_name]["container"].get("args", [])).lower() or \
            PIPELINE_IMAGE in templates[step_name]["container"]["image"]
        step_inputs = {
            p["name"] for p in templates[step_name]["inputs"]["parameters"]
        }
        assert "store_id" in step_inputs


def test_hydra_active_merge_step_follows_er_and_reads_hydra_token() -> None:
    wt = build_workflow_template(backend="hydra")
    assert_workflow_template_contract(wt, backend="hydra")
    templates = {t["name"]: t for t in wt["spec"]["templates"]}
    dag_tasks = {t["name"]: t for t in templates["stage1"]["dag"]["tasks"]}
    assert dag_tasks["active-merge"]["dependencies"] == ["er-classify"]
    step = templates["active-merge"]
    assert step["container"]["command"][-1] == "pipeline.hydra_load"
    assert "/work/ingest.jsonl" in step["container"]["args"]
    token = next(e for e in step["container"]["env"] if e["name"] == "HYDRA_AUTH_TOKEN")
    assert token["valueFrom"]["secretKeyRef"] == {"name": "hydradb-auth", "key": "auth-token"}
    assert step["retryStrategy"]["limit"] >= 1


def test_puppy_workflow_template_schema_deploy_only() -> None:
    wt = build_workflow_template(backend="puppy")
    assert_workflow_template_contract(wt, backend="puppy")
    params = {
        p["name"]: p
        for p in wt["spec"]["arguments"]["parameters"]
    }
    assert params["tenant_id"]["value"] == "dart"
    assert params["store_id"]["value"] == "puppy"
    templates = {t["name"]: t for t in wt["spec"]["templates"]}
    assert "load-source" in templates
    assert "deploy-schema" in templates
    dag_tasks = {t["name"]: t for t in templates["stage1"]["dag"]["tasks"]}
    assert dag_tasks["deploy-schema"]["dependencies"] == ["load-source"]
    assert "fetch-source" not in templates
    assert "pre-er" not in templates
    assert "er-classify" not in templates
    assert "active-merge" not in templates
    load_args = templates["load-source"]["container"]["args"]
    assert "--store-id" in load_args
    assert "{{inputs.parameters.store_id}}" in load_args


PUPPYGRAPH_SCHEMA_URL = "http://puppygraph.loom.svc.cluster.local:8081/schema"


def _puppygraph_url(wt: dict) -> str | None:
    step = next(t for t in wt["spec"]["templates"] if t["name"] == "deploy-schema")
    env = {e["name"]: e.get("value") for e in step["container"].get("env") or []}
    return env.get("PUPPYGRAPH_URL")


def test_puppy_deploy_schema_targets_in_cluster_puppygraph() -> None:
    assert _puppygraph_url(build_workflow_template(backend="puppy")) == PUPPYGRAPH_SCHEMA_URL
    loaded = load_deploy_argo_dir(DEPLOY_ARGO)
    puppy = next(
        d
        for d in loaded.manifests
        if d["kind"] == "WorkflowTemplate"
        and d["metadata"]["labels"]["loom.didim.app/backend"] == "puppy"
    )
    assert _puppygraph_url(puppy) == PUPPYGRAPH_SCHEMA_URL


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
    assert cron_params.get("tenant_id") == "dart"
    assert cron_params.get("store_id") == "hydra"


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
    assert "PersistentVolumeClaim" in kinds
    pvc = next(d for d in loaded.manifests if d["kind"] == "PersistentVolumeClaim")
    assert pvc["metadata"]["name"] == "loom-stage1-work"
    hydra = next(
        d
        for d in loaded.manifests
        if d["kind"] == "WorkflowTemplate"
        and d["metadata"]["labels"]["loom.didim.app/backend"] == "hydra"
    )
    hydra_templates = {t["name"]: t for t in hydra["spec"]["templates"]}
    assert "fetch-source" in hydra_templates
    hydra_params = {
        p["name"]: p.get("value")
        for p in hydra["spec"]["arguments"]["parameters"]
    }
    assert hydra_params["tenant_id"] == "dart"
    assert hydra_params["store_id"] == "hydra"
    puppy = next(
        d
        for d in loaded.manifests
        if d["kind"] == "WorkflowTemplate"
        and d["metadata"]["labels"]["loom.didim.app/backend"] == "puppy"
    )
    puppy_templates = {t["name"] for t in puppy["spec"]["templates"]}
    assert "fetch-source" not in puppy_templates
    assert "load-source" in puppy_templates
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
