"""M4: pilot tenant mode — Pipeline batch once (Hydra Stage1 observation)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import pytest

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from pipeline.batch import (
    BatchObservation,
    BatchRunError,
    PILOT_ONTOLOGY_VERSION,
    PILOT_SERVICE_ACCOUNT,
    build_oneshot_workflow,
    build_pipeline_service_account,
    run_pilot_batch_once,
)
from pipeline.embed import EMBED_DIM
from pipeline.er import ActiveCandidate
from pipeline.types import (
    ExtractedEntity,
    ExtractedRelationship,
    ExtractPayload,
)


ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tenants" / "demo" / "ontology.yaml"
DEMO_CATALOG = ROOT / "tenants" / "demo" / "stores" / "hydra" / "catalog.yaml"


class _FakeEmbedder:
    def __init__(self, dim: int = EMBED_DIM) -> None:
        self.dim = dim
        self.calls: list[str] = []

    def embed(self, text: str) -> Sequence[float]:
        self.calls.append(text)
        seed = sum(ord(c) for c in text) % 97
        return [((seed + i) % 97) / 97.0 for i in range(self.dim)]


class _FakeLlm:
    def __init__(self, payload: ExtractPayload) -> None:
        self.calls = 0
        self._payload = payload

    def extract(self, *, text: str, schema: dict[str, Any]) -> ExtractPayload:
        self.calls += 1
        return self._payload


def _pilot_artifacts() -> dict[str, Any]:
    return compile_artifacts(load_ontology(PILOT), load_catalog(DEMO_CATALOG))


def test_run_pilot_batch_once_stamps_meta_and_counts() -> None:
    artifacts = _pilot_artifacts()
    schema = artifacts["extract_schema"]
    llm = _FakeLlm(
        ExtractPayload(
            entities=[
                ExtractedEntity(
                    type="Person",
                    properties={"ext_id": "p-1", "name": "Ada"},
                ),
                ExtractedEntity(
                    type="Organization",
                    properties={"ext_id": "o-1", "name": "Acme"},
                ),
            ],
            relationships=[
                ExtractedRelationship(
                    type="WORKS_AT",
                    from_type="Person",
                    from_keys={"ext_id": "p-1"},
                    to_type="Organization",
                    to_keys={"ext_id": "o-1"},
                    properties={},
                )
            ],
        )
    )
    obs = run_pilot_batch_once(
        [{"source_id": "doc-1", "text": "Ada works at Acme"}],
        ontology_path=PILOT,
        catalog_path=DEMO_CATALOG,
        llm=llm,
        embedder=_FakeEmbedder(),
        run_id="run-pilot-1",
        source_version="fixture-v1",
        started_at="2026-12-16T02:00:00Z",
    )
    assert isinstance(obs, BatchObservation)
    assert obs.meta.run_id == "run-pilot-1"
    assert obs.meta.store_id == "hydra"
    assert obs.meta.ontology_version == PILOT_ONTOLOGY_VERSION
    assert obs.meta.backend == "hydra"
    assert obs.meta.source_version == "fixture-v1"
    assert schema["store_id"] == "hydra"
    assert obs.ok_entity_count == 2
    assert obs.ok_relationship_count == 1
    assert obs.schema_pending_count == 0
    assert obs.unmatched_count == 2  # no Active candidates → new
    assert obs.active_merge_count == 0
    assert obs.er_pending_count == 0
    assert obs.rejected_count == 0
    assert obs.index_record_count == 2
    assert llm.calls == 1


def test_run_pilot_batch_once_classifies_er_against_active() -> None:
    obs = run_pilot_batch_once(
        [
            {
                "source_id": "doc-1",
                "text": "",
                "fields": {
                    "type": "Person",
                    "ext_id": "p-1",
                    "name": "Ada",
                },
            }
        ],
        ontology_path=PILOT,
        catalog_path=DEMO_CATALOG,
        llm=None,
        embedder=_FakeEmbedder(),
        active_candidates=[
            ActiveCandidate(
                id="Person:p-1",
                label="Person",
                properties={"ext_id": "p-1", "name": "Ada"},
                embedding=None,
            )
        ],
        run_id="run-pilot-er",
        source_version="v1",
        started_at="2026-12-16T02:00:00Z",
    )
    assert obs.ok_entity_count == 1
    assert obs.active_merge_count == 1
    assert obs.unmatched_count == 0
    assert obs.er_pending_count == 0
    assert obs.rejected_count == 0


def test_run_pilot_batch_once_rejects_non_hydra_catalog() -> None:
    puppy_catalog = {
        **load_catalog(DEMO_CATALOG),
        "backend": "puppy",
        "sources": [
            {
                "name": "primary",
                "type": "postgresql",
                "secret_ref": "tenants/demo/primary",
            }
        ],
        "mappings": {
            "entities": {
                "Person": {
                    "catalog": "primary",
                    "schema": "public",
                    "table": "people",
                    "fields": {"ext_id": "id", "name": "name"},
                }
            },
            "relationships": {},
        },
    }
    with pytest.raises(BatchRunError, match="hydra"):
        run_pilot_batch_once(
            [],
            ontology=load_ontology(PILOT),
            catalog=puppy_catalog,
            embedder=_FakeEmbedder(),
            run_id="x",
            source_version="v1",
            started_at="2026-12-16T02:00:00Z",
        )


def test_build_oneshot_workflow_refs_hydra_template() -> None:
    wf = build_oneshot_workflow(
        backend="hydra",
        run_id="run-once-1",
        tenant_id="demo",
        ontology_version="0.1.0",
        source_version="src-1",
    )
    assert wf["kind"] == "Workflow"
    assert wf["metadata"]["namespace"] == "loom"
    assert wf["spec"]["serviceAccountName"] == PILOT_SERVICE_ACCOUNT
    assert wf["spec"]["workflowTemplateRef"]["name"] == "loom-hydra-stage1"
    params = {
        p["name"]: p["value"] for p in wf["spec"]["arguments"]["parameters"]
    }
    assert params["run_id"] == "run-once-1"
    assert params["tenant_id"] == "demo"
    assert params["store_id"] == "hydra"
    assert params["backend"] == "hydra"
    assert params["ontology_version"] == "0.1.0"


def test_pipeline_service_account_manifest() -> None:
    sa = build_pipeline_service_account()
    assert sa["kind"] == "ServiceAccount"
    assert sa["metadata"]["name"] == PILOT_SERVICE_ACCOUNT
    assert sa["metadata"]["namespace"] == "loom"
