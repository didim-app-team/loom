"""Argo Workflows orchestration for Stage1 (controller UI off; Cron + Template)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

ARGO_CONTROLLER_NS = "argo"
LOOM_WORKFLOW_NS = "loom"
PIPELINE_IMAGE = "ghcr.io/didim-app-team/loom-pipeline:main"
DEFAULT_CRON_SCHEDULE = "0 2 * * *"  # daily 02:00 UTC
DEFAULT_RETRY_LIMIT = 2
HYDRA_TEMPLATE_NAME = "loom-hydra-stage1"
PUPPY_TEMPLATE_NAME = "loom-puppy-stage1"
HYDRA_CRON_NAME = "loom-hydra-stage1-daily"
PUPPY_CRON_NAME = "loom-puppy-stage1-daily"

_PARAM_NAMES = (
    "run_id",
    "tenant_id",
    "store_id",
    "ontology_version",
    "source_version",
    "backend",
)
WORK_PVC_NAME = "loom-stage1-work"
WORK_MOUNT_PATH = "/work"
OPENDART_SECRET_NAME = "loom-opendart"
HYDRA_AUTH_SECRET_NAME = "hydradb-auth"
PUPPYGRAPH_SCHEMA_URL = f"http://puppygraph.{LOOM_WORKFLOW_NS}.svc.cluster.local:8081/schema"
FETCH_SOURCE_STEP = "fetch-source"


class ArgoOrchestrationError(ValueError):
    """Invalid Argo controller / WorkflowTemplate / CronWorkflow contract."""


@dataclass(frozen=True)
class ArgoBundle:
    controller_namespace: str
    controller_values: dict[str, Any]
    manifests: list[dict[str, Any]]


@dataclass(frozen=True)
class DeployArgoLoad:
    controller_values: dict[str, Any]
    manifests: list[dict[str, Any]]


def build_controller_helm_values() -> dict[str, Any]:
    """Helm values for argo/argo-workflows — controller only; Server/UI off."""
    return {
        "server": {
            "enabled": False,
            "ingress": {"enabled": False},
        },
        "controller": {
            "workflowNamespaces": [LOOM_WORKFLOW_NS],
        },
        "ui": {"enabled": False},
        "workflow": {
            "serviceAccount": {"create": True},
        },
    }


def assert_controller_server_disabled(values: Mapping[str, Any]) -> None:
    server = values.get("server")
    if not isinstance(server, Mapping):
        raise ArgoOrchestrationError("controller values missing server block")
    if server.get("enabled") is not False:
        raise ArgoOrchestrationError("Argo server must be disabled (server.enabled=false)")
    ingress = server.get("ingress")
    if isinstance(ingress, Mapping) and ingress.get("enabled") is True:
        raise ArgoOrchestrationError("Argo server ingress must stay disabled")
    ui = values.get("ui")
    if isinstance(ui, Mapping) and ui.get("enabled") is True:
        raise ArgoOrchestrationError("Argo UI must be disabled")


LOAD_SOURCE_STEP = "load-source"


def _default_tenant_id(backend: str) -> str:
    # M5: puppy is tenants/dart/stores/puppy (same tenant as hydra).
    return "dart"


def _default_ontology_version(tenant_id: str) -> str:
    root = Path(__file__).resolve().parents[3]
    onto_path = root / "tenants" / tenant_id / "ontology.yaml"
    if onto_path.is_file():
        with onto_path.open(encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        if isinstance(raw, Mapping) and raw.get("ontology_version"):
            return str(raw["ontology_version"])
    return "0.4.1"


def _default_store_id(backend: str) -> str:
    """Default store_id matches Stage1 backend store under tenants/dart/stores/."""
    if backend in {"hydra", "puppy"}:
        return backend
    raise ArgoOrchestrationError(f"unsupported backend for default store_id: {backend!r}")


def _common_parameters(*, backend: str) -> list[dict[str, Any]]:
    tenant_id = _default_tenant_id(backend)
    return [
        {"name": "run_id", "value": ""},
        {"name": "tenant_id", "value": tenant_id},
        {"name": "store_id", "value": _default_store_id(backend)},
        {"name": "ontology_version", "value": _default_ontology_version(tenant_id)},
        {"name": "source_version", "value": ""},
        {"name": "backend", "value": backend},
    ]


def _retry() -> dict[str, Any]:
    return {"limit": DEFAULT_RETRY_LIMIT, "retryPolicy": "Always"}


def _work_mount() -> dict[str, str]:
    return {"name": "work", "mountPath": WORK_MOUNT_PATH}


def _python_step(
    *,
    name: str,
    module_hint: str,
    extra_args: list[str] | None = None,
    mount_work: bool = False,
    env: list[dict[str, Any]] | None = None,
    outputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Container step: Python image; module_hint documents the pipeline entry."""
    args = [
        "--run-id",
        "{{inputs.parameters.run_id}}",
        "--tenant-id",
        "{{inputs.parameters.tenant_id}}",
        "--store-id",
        "{{inputs.parameters.store_id}}",
        "--ontology-version",
        "{{inputs.parameters.ontology_version}}",
        "--source-version",
        "{{inputs.parameters.source_version}}",
        "--backend",
        "{{inputs.parameters.backend}}",
    ]
    if extra_args:
        args.extend(extra_args)
    container: dict[str, Any] = {
        "image": PIPELINE_IMAGE,
        "command": ["python", "-m", module_hint],
        "args": args,
    }
    if mount_work:
        container["volumeMounts"] = [_work_mount()]
    if env:
        container["env"] = list(env)
    step: dict[str, Any] = {
        "name": name,
        "retryStrategy": _retry(),
        "inputs": {
            "parameters": [{"name": n} for n in _PARAM_NAMES],
        },
        "container": container,
    }
    if outputs:
        step["outputs"] = outputs
    return step


def _dag_task(
    name: str,
    template: str,
    *,
    dependencies: list[str] | None = None,
    source_version: str | None = None,
) -> dict[str, Any]:
    params = []
    for n in _PARAM_NAMES:
        value = f"{{{{workflow.parameters.{n}}}}}"
        if n == "source_version" and source_version is not None:
            value = source_version
        params.append({"name": n, "value": value})
    task: dict[str, Any] = {
        "name": name,
        "template": template,
        "arguments": {"parameters": params},
    }
    if dependencies:
        task["dependencies"] = list(dependencies)
    return task


def build_workflow_template(*, backend: str) -> dict[str, Any]:
    if backend == "hydra":
        name = HYDRA_TEMPLATE_NAME
        fetched_sv = "{{tasks.fetch-source.outputs.parameters.source_version}}"
        templates = [
            {
                "name": "stage1",
                "dag": {
                    "tasks": [
                        _dag_task(FETCH_SOURCE_STEP, FETCH_SOURCE_STEP),
                        _dag_task(
                            "pre-er",
                            "pre-er",
                            dependencies=[FETCH_SOURCE_STEP],
                            source_version=fetched_sv,
                        ),
                        _dag_task(
                            "embed-index",
                            "embed-index",
                            dependencies=["pre-er"],
                            source_version=fetched_sv,
                        ),
                        _dag_task(
                            "er-classify",
                            "er-classify",
                            dependencies=["embed-index"],
                            source_version=fetched_sv,
                        ),
                        _dag_task(
                            "active-merge",
                            "active-merge",
                            dependencies=["er-classify"],
                            source_version=fetched_sv,
                        ),
                    ],
                },
            },
            _python_step(
                name=FETCH_SOURCE_STEP,
                module_hint="pipeline.fetch_source",
                extra_args=["--out-dir", WORK_MOUNT_PATH],
                mount_work=True,
                env=[
                    {
                        "name": "DART_CRTFC_KEY",
                        "valueFrom": {
                            "secretKeyRef": {
                                "name": OPENDART_SECRET_NAME,
                                "key": "crtfc_key",
                            }
                        },
                    }
                ],
                outputs={
                    "parameters": [
                        {
                            "name": "source_version",
                            "valueFrom": {"path": f"{WORK_MOUNT_PATH}/source_version"},
                        }
                    ]
                },
            ),
            _python_step(
                name="pre-er",
                module_hint="pipeline.hydra_path",
                extra_args=["--ingest", f"{WORK_MOUNT_PATH}/ingest.jsonl"],
                mount_work=True,
            ),
            _python_step(name="embed-index", module_hint="pipeline.loom_index", mount_work=True),
            _python_step(name="er-classify", module_hint="pipeline.er", mount_work=True),
            _python_step(
                name="active-merge",
                module_hint="pipeline.hydra_load",
                extra_args=["--ingest", f"{WORK_MOUNT_PATH}/ingest.jsonl"],
                mount_work=True,
                env=[
                    {
                        "name": "HYDRA_AUTH_TOKEN",
                        "valueFrom": {
                            "secretKeyRef": {"name": HYDRA_AUTH_SECRET_NAME, "key": "auth-token"}
                        },
                    }
                ],
            ),
        ]
    elif backend == "puppy":
        name = PUPPY_TEMPLATE_NAME
        pg_env = [
            {
                "name": "PUPPY_PG_PASSWORD",
                "valueFrom": {
                    "secretKeyRef": {
                        "name": "puppy-postgres",
                        "key": "POSTGRES_PASSWORD",
                    }
                },
            }
        ]
        dart_pg_env = [
            {
                "name": "DART_CRTFC_KEY",
                "valueFrom": {
                    "secretKeyRef": {
                        "name": OPENDART_SECRET_NAME,
                        "key": "crtfc_key",
                    }
                },
            },
            *pg_env,
        ]
        templates = [
            {
                "name": "stage1",
                "dag": {
                    "tasks": [
                        _dag_task("corp-master", "corp-master"),
                        _dag_task("corp-profile", "corp-profile", dependencies=["corp-master"]),
                        _dag_task("stake-filings", "stake-filings", dependencies=["corp-master"]),
                        _dag_task("fnltt-bulk", "fnltt-bulk", dependencies=["corp-master"]),
                        _dag_task(
                            "graph-views",
                            "graph-views",
                            dependencies=["corp-profile", "stake-filings", "fnltt-bulk"],
                        ),
                        _dag_task(
                            LOAD_SOURCE_STEP,
                            LOAD_SOURCE_STEP,
                            dependencies=["graph-views"],
                        ),
                        _dag_task(
                            "deploy-schema",
                            "deploy-schema",
                            dependencies=[LOAD_SOURCE_STEP],
                        ),
                    ],
                },
            },
            _python_step(
                name="corp-master",
                module_hint="pipeline.opendart.pg",
                extra_args=[
                    "--corp-master",
                    "--apply",
                    "--dump-dir",
                    f"{WORK_MOUNT_PATH}/opendart/corpcode.xml",
                ],
                mount_work=True,
                env=dart_pg_env,
            ),
            _python_step(
                name="corp-profile",
                module_hint="pipeline.opendart.pg",
                extra_args=[
                    "--corp-profile",
                    "--apply",
                    "--dump-dir",
                    f"{WORK_MOUNT_PATH}/opendart/company",
                ],
                mount_work=True,
                env=dart_pg_env,
            ),
            _python_step(
                name="stake-filings",
                module_hint="pipeline.opendart.stake",
                extra_args=[
                    "--apply",
                    "--dump-dir",
                    f"{WORK_MOUNT_PATH}/opendart/stake",
                ],
                mount_work=True,
                env=dart_pg_env,
            ),
            _python_step(
                name="fnltt-bulk",
                module_hint="pipeline.opendart.fnltt",
                extra_args=[
                    "--apply",
                    "--dump-dir",
                    f"{WORK_MOUNT_PATH}/opendart/fnltt",
                ],
                mount_work=True,
                env=pg_env,
            ),
            _python_step(
                name="graph-views",
                module_hint="pipeline.opendart.graph_views",
                extra_args=["--apply"],
                env=pg_env,
            ),
            _python_step(
                name=LOAD_SOURCE_STEP,
                module_hint="pipeline.opendart.pg",
                extra_args=["--apply"],
                env=dart_pg_env,
            ),
            _python_step(
                name="deploy-schema",
                module_hint="pipeline.puppy_path",
                env=[*pg_env, {"name": "PUPPYGRAPH_URL", "value": PUPPYGRAPH_SCHEMA_URL}],
            ),
        ]
    else:
        raise ArgoOrchestrationError(f"unsupported backend for WorkflowTemplate: {backend!r}")

    doc = {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "WorkflowTemplate",
        "metadata": {
            "name": name,
            "namespace": LOOM_WORKFLOW_NS,
            "labels": {
                "app.kubernetes.io/part-of": "loom",
                "loom.didim.app/backend": backend,
            },
        },
        "spec": {
            "entrypoint": "stage1",
            "serviceAccountName": "loom-pipeline",
            "arguments": {"parameters": _common_parameters(backend=backend)},
            "templates": templates,
            "volumes": [
                {
                    "name": "work",
                    "persistentVolumeClaim": {"claimName": WORK_PVC_NAME},
                }
            ],
        },
    }
    return doc


def assert_workflow_template_contract(doc: Mapping[str, Any], *, backend: str) -> None:
    if doc.get("kind") != "WorkflowTemplate":
        raise ArgoOrchestrationError("expected WorkflowTemplate")
    meta = doc.get("metadata") or {}
    if meta.get("namespace") != LOOM_WORKFLOW_NS:
        raise ArgoOrchestrationError(f"WorkflowTemplate namespace must be {LOOM_WORKFLOW_NS}")
    labels = meta.get("labels") or {}
    if labels.get("loom.didim.app/backend") != backend:
        raise ArgoOrchestrationError("WorkflowTemplate backend label mismatch")
    spec = doc.get("spec") or {}
    params = {p["name"] for p in (spec.get("arguments") or {}).get("parameters") or []}
    if "run_id" not in params:
        raise ArgoOrchestrationError("WorkflowTemplate must declare run_id parameter")
    if "store_id" not in params:
        raise ArgoOrchestrationError("WorkflowTemplate must declare store_id parameter")
    expected_store = _default_store_id(backend)
    store_values = {
        p.get("value")
        for p in (spec.get("arguments") or {}).get("parameters") or []
        if p.get("name") == "store_id"
    }
    if expected_store not in store_values:
        raise ArgoOrchestrationError(
            f"WorkflowTemplate store_id default must be {expected_store!r} for backend {backend!r}"
        )
    templates = {t["name"]: t for t in spec.get("templates") or []}
    if "stage1" not in templates:
        raise ArgoOrchestrationError("WorkflowTemplate missing stage1 entrypoint template")
    if backend == "hydra":
        for required in (FETCH_SOURCE_STEP, "pre-er", "embed-index", "er-classify", "active-merge"):
            if required not in templates:
                raise ArgoOrchestrationError(f"hydra template missing step {required}")
            _assert_step_retry(templates[required], required)
        dag_tasks = {
            t["name"]: t
            for t in ((templates.get("stage1") or {}).get("dag") or {}).get("tasks") or []
        }
        if (dag_tasks.get("pre-er") or {}).get("dependencies") != [FETCH_SOURCE_STEP]:
            raise ArgoOrchestrationError("hydra pre-er must depend on fetch-source")
    elif backend == "puppy":
        for required in (
            "corp-master",
            "corp-profile",
            "stake-filings",
            "fnltt-bulk",
            "graph-views",
            LOAD_SOURCE_STEP,
            "deploy-schema",
        ):
            if required not in templates:
                raise ArgoOrchestrationError(f"puppy template missing {required}")
            _assert_step_retry(templates[required], required)
        dag_tasks = {
            t["name"]: t
            for t in ((templates.get("stage1") or {}).get("dag") or {}).get("tasks") or []
        }
        if (dag_tasks.get("deploy-schema") or {}).get("dependencies") != [LOAD_SOURCE_STEP]:
            raise ArgoOrchestrationError("puppy deploy-schema must depend on load-source")
        for forbidden in (FETCH_SOURCE_STEP, "pre-er", "embed-index", "er-classify", "active-merge"):
            if forbidden in templates:
                raise ArgoOrchestrationError(f"puppy template must not include {forbidden}")
    else:
        raise ArgoOrchestrationError(f"unsupported backend: {backend!r}")


def _assert_step_retry(template: Mapping[str, Any], name: str) -> None:
    retry = template.get("retryStrategy") or {}
    limit = retry.get("limit")
    if not isinstance(limit, int) or limit < 1:
        raise ArgoOrchestrationError(f"step {name} requires retryStrategy.limit >= 1")
    container = template.get("container") or {}
    if container.get("image") != PIPELINE_IMAGE:
        raise ArgoOrchestrationError(f"step {name} must use PIPELINE_IMAGE")


def build_cron_workflow(*, backend: str, template_name: str) -> dict[str, Any]:
    if backend == "hydra":
        name = HYDRA_CRON_NAME
    elif backend == "puppy":
        name = PUPPY_CRON_NAME
    else:
        raise ArgoOrchestrationError(f"unsupported backend for CronWorkflow: {backend!r}")

    tenant_id = _default_tenant_id(backend)
    return {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "CronWorkflow",
        "metadata": {
            "name": name,
            "namespace": LOOM_WORKFLOW_NS,
            "labels": {
                "app.kubernetes.io/part-of": "loom",
                "loom.didim.app/backend": backend,
            },
        },
        "spec": {
            "schedule": DEFAULT_CRON_SCHEDULE,
            "timezone": "UTC",
            "concurrencyPolicy": "Forbid",
            "successfulJobsHistoryLimit": 3,
            "failedJobsHistoryLimit": 3,
            "workflowSpec": {
                "workflowTemplateRef": {"name": template_name},
                "arguments": {
                    "parameters": [
                        {"name": "run_id", "value": "{{workflow.name}}"},
                        {"name": "tenant_id", "value": tenant_id},
                        {"name": "store_id", "value": _default_store_id(backend)},
                        {"name": "ontology_version", "value": _default_ontology_version(tenant_id)},
                        {"name": "source_version", "value": "{{workflow.creationTimestamp}}"},
                        {"name": "backend", "value": backend},
                    ],
                },
            },
        },
    }


def assert_cron_refs_template(doc: Mapping[str, Any], *, template_name: str) -> None:
    if doc.get("kind") != "CronWorkflow":
        raise ArgoOrchestrationError("expected CronWorkflow")
    spec = doc.get("spec") or {}
    if not spec.get("schedule"):
        raise ArgoOrchestrationError("CronWorkflow missing schedule")
    wf = spec.get("workflowSpec") or {}
    ref = (wf.get("workflowTemplateRef") or {}).get("name")
    if ref != template_name:
        raise ArgoOrchestrationError(
            f"CronWorkflow template ref {ref!r} != expected {template_name!r}"
        )
    params = {
        p["name"]: p.get("value")
        for p in (wf.get("arguments") or {}).get("parameters") or []
    }
    if "run_id" not in params:
        raise ArgoOrchestrationError("CronWorkflow must pass run_id")
    if "store_id" not in params:
        raise ArgoOrchestrationError("CronWorkflow must pass store_id")


def build_argo_bundle() -> ArgoBundle:
    hydra_wt = build_workflow_template(backend="hydra")
    puppy_wt = build_workflow_template(backend="puppy")
    manifests = [
        hydra_wt,
        puppy_wt,
        build_cron_workflow(backend="hydra", template_name=hydra_wt["metadata"]["name"]),
        build_cron_workflow(backend="puppy", template_name=puppy_wt["metadata"]["name"]),
    ]
    return ArgoBundle(
        controller_namespace=ARGO_CONTROLLER_NS,
        controller_values=build_controller_helm_values(),
        manifests=manifests,
    )


def load_deploy_argo_dir(path: Path | str) -> DeployArgoLoad:
    root = Path(path)
    values_path = root / "values-controller.yaml"
    if not values_path.is_file():
        raise ArgoOrchestrationError(f"missing {values_path}")
    with values_path.open(encoding="utf-8") as f:
        controller_values = yaml.safe_load(f)
    if not isinstance(controller_values, dict):
        raise ArgoOrchestrationError("values-controller.yaml must be a mapping")

    manifests: list[dict[str, Any]] = []
    for name in (
        "serviceaccount-pipeline.yaml",
        "pvc-stage1-work.yaml",
        "workflow-template-hydra.yaml",
        "workflow-template-puppy.yaml",
        "cronworkflow-hydra.yaml",
        "cronworkflow-puppy.yaml",
    ):
        p = root / name
        if not p.is_file():
            raise ArgoOrchestrationError(f"missing {p}")
        with p.open(encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        if not isinstance(doc, dict):
            raise ArgoOrchestrationError(f"{name} must be a single mapping document")
        manifests.append(doc)
    return DeployArgoLoad(controller_values=controller_values, manifests=manifests)
