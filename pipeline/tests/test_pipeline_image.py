"""LOO-F406: Argo stage1 image `PIPELINE_IMAGE` must be built and pushed from this repo."""

from __future__ import annotations

from pathlib import Path

import yaml

from pipeline.argo import PIPELINE_IMAGE

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "pipeline" / "Dockerfile"
WORKFLOW = ROOT / ".github" / "workflows" / "pipeline-image.yml"


def _image_repo_and_tag() -> tuple[str, str]:
    repo, tag = PIPELINE_IMAGE.rsplit(":", 1)
    return repo, tag


def test_dockerfile_installs_monorepo_and_ships_tenants() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert text.startswith("FROM python:3.12")
    for src in ("pyproject.toml", "compiler/src", "pipeline/src", "mcp/src", "tenants"):
        assert f"COPY {src}" in text, src
    assert "pip install" in text
    # pipeline CLIs resolve `tenants/<id>/…` relative to CWD.
    assert "WORKDIR /app" in text
    assert "COPY tenants ./tenants" in text


def test_dockerignore_excludes_local_data_and_venv() -> None:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for pat in ("data", ".venv", ".git"):
        assert pat in lines, pat


def test_workflow_pushes_pipeline_image_on_main() -> None:
    wf = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    on = wf.get("on") or wf.get(True)
    assert "main" in on["push"]["branches"]
    job = next(iter(wf["jobs"].values()))
    assert job["permissions"]["packages"] == "write"
    build = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action"))
    repo, tag = _image_repo_and_tag()
    assert build["with"]["push"] is True
    assert build["with"]["file"] == "pipeline/Dockerfile"
    assert build["with"]["context"] == "."
    assert f"{repo}:{tag}" in build["with"]["tags"]
    assert set(build["with"]["platforms"].split(",")) == {"linux/amd64", "linux/arm64"}
    assert any(str(s.get("uses", "")).startswith("docker/setup-qemu-action") for s in job["steps"])


def test_argo_templates_reference_same_image() -> None:
    argo_dir = ROOT / "deploy" / "k8s" / "argo"
    for name in ("workflow-template-hydra.yaml", "workflow-template-puppy.yaml"):
        wt = yaml.safe_load((argo_dir / name).read_text(encoding="utf-8"))
        images = {t["container"]["image"] for t in wt["spec"]["templates"] if "container" in t}
        assert images == {PIPELINE_IMAGE}, name
