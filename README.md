# loom

온톨로지 중심으로 지식을 적재하고, 에이전트가 온톨로지 기준으로 검색하게 하는 프로젝트다.  
이름 **loom**은 영어 *베틀*(weaving loom)에서 왔다 — 온톨로지·관계·검색을 씨실·날실처럼 짜 넣는다는 뜻.


- **정본**: git Canonical Ontology (`ontology/*.yaml`, 논리 모델만)
- **테넌트**: `tenants/<id>/catalog.yaml` — `backend: hydra` \| `puppy` (하나만), 원천·`source_mapping`
- **적재(Stage1)**: Pipeline — Hydra면 추출·`pending_review`(reason 구분); Puppy면 schema 배포만
- **사용(Stage2)**: MCP — 온톨로지-가드 Cypher + 통합 `search_entities`(내부 `loom`/exact); 인스턴스당 테넌트·버전·백엔드 하나
- **백엔드**: self-host HydraDB / PuppyGraph
- **코드**: Python 모노레포 (`compiler` · `pipeline` · `mcp`) — 루트 `.venv` + `pyproject.toml`

**M0a**: OrbStack K8s 인프라 스모크. **M1**: `compiler/` TDD 착수.

## 문서

| 문서 | 내용 |
|------|------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 컴포넌트 간 계약·인터페이스 |
| [ROADMAP.md](ROADMAP.md) | 마일스톤·착수 조건 |
| [AGENTS.md](AGENTS.md) | 기여자·에이전트 워크플로 |
| [deploy/SETUP.md](deploy/SETUP.md) | OrbStack 배포·스모크 런북 |
| [ontology/DESIGN.md](ontology/DESIGN.md) | 논리 온톨로지 |
| [compiler/DESIGN.md](compiler/DESIGN.md) | 컴파일러 |
| [pipeline/DESIGN.md](pipeline/DESIGN.md) | Stage1 |
| [mcp/DESIGN.md](mcp/DESIGN.md) | Stage2 |

## Quickstart

**인프라 (M0a)**

```bash
kubectl config use-context orbstack
bash deploy/k8s/base/smoke.sh
```

상세는 [deploy/SETUP.md](deploy/SETUP.md).

**Python 모노레포 (M1+)**

```bash
uv venv .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest
```

`compiler/` Commands: [compiler/DESIGN.md](compiler/DESIGN.md).
