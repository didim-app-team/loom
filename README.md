# loom

온톨로지 중심으로 지식을 적재하고, 에이전트가 온톨로지 기준으로 검색하게 하는 프로젝트다.  
이름 **loom**은 영어 *베틀*(weaving loom)에서 왔다 — 온톨로지·관계·검색을 씨실·날실처럼 짜 넣는다는 뜻.


- **정본**: 테넌트 Canonical Ontology (`tenants/<id>/ontology.yaml`, 논리 모델만)
- **테넌트 / 스토어**: 테넌트=여러 스토어 묶음; `tenants/<id>/stores/<store_id>/catalog.yaml`
- **적재(Stage1)**: Pipeline — OpenDART를 `puppy-postgres` schema `dart` 테이블로 upsert
- **사용(Stage2)**: MCP — 온톨로지 가드 질의. 그래프 조회 엔진은 M10
- **백엔드**: PostgreSQL `puppy-postgres` (DART 정본)
- **코드**: Python 모노레포 (`compiler` · `pipeline` · `mcp`) — 루트 `.venv` + `pyproject.toml`

**M9**: DART를 `puppy-postgres`에 적재. HydraDB·PuppyGraph는 배포하지 않는다.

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
