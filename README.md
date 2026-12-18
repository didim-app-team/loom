# loom

온톨로지 중심으로 지식을 적재하고, 에이전트가 온톨로지 기준으로 검색하게 하는 프로젝트다.  
이름 **loom**은 영어 *베틀*(weaving loom)에서 왔다 — 온톨로지·관계·검색을 씨실·날실처럼 짜 넣는다는 뜻.


- **정본**: 테넌트 Canonical Ontology (`tenants/<id>/ontology.yaml`, 논리 모델만)
- **테넌트 / 스토어**: 테넌트=여러 스토어 묶음; `tenants/<id>/stores/<store_id>/catalog.yaml` — 스토어당 `backend: hydra` \| `puppy`, `hosts`·원천·mappings
- **적재(Stage1)**: Pipeline — Hydra 스토어면 추출·`pending_review`; Puppy 스토어면 schema 배포만 (스토어 단위)
- **사용(Stage2)**: MCP — 온톨로지-가드 Cypher + `search_entities`; 인스턴스=테넌트·버전(멀티 스토어). 교차 조인·다홉 엔진은 M8
- **백엔드**: self-host HydraDB / PuppyGraph (격리 키 `store_id`)
- **코드**: Python 모노레포 (`compiler` · `pipeline` · `mcp`) — 루트 `.venv` + `pyproject.toml`

**M4** 완료. **M5**: 멀티 스토어 계약·디렉터리 골격. 런타임 이전은 M6–M8.

## 문서

| 문서 | 내용 |
|------|------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 컴포넌트 간 계약·인터페이스 |
| [ROADMAP.md](ROADMAP.md) | 마일스톤·착수 조건 |
| [AGENTS.md](AGENTS.md) | 기여자·에이전트 워크플로 |
| [deploy/SETUP.md](deploy/SETUP.md) | OrbStack 배포·스모크 런북 |
| [tenants/DESIGN.md](tenants/DESIGN.md) | 온톨로지 스키마·테넌트/스토어 배치 |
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
