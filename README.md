# loom

온톨로지 중심으로 지식을 적재하고, 에이전트가 온톨로지 기준으로 검색하게 하는 프로젝트다.  
이름 **loom**은 영어 *베틀*(weaving loom)에서 왔다 — 온톨로지·관계·검색을 씨실·날실처럼 짜 넣는다는 뜻.


- **정본**: git Canonical Ontology (`ontology/*.yaml`, 논리 모델만)
- **테넌트**: `tenants/<id>/catalog.yaml` — `backend: hydra` \| `puppy` (하나만), 원천·`source_mapping`
- **적재(Stage1)**: Pipeline — Hydra면 추출·`pending_review`(reason 구분); Puppy면 schema 배포만
- **사용(Stage2)**: MCP — 온톨로지-가드 Cypher + 통합 `search_entities`(내부 `loom`/exact); 인스턴스당 테넌트·버전·백엔드 하나
- **백엔드**: self-host HydraDB / PuppyGraph
- **코드**: Python 모노레포 (`compiler` · `pipeline` · `mcp`) — 착수 후 `.venv`

현재는 **설계 단계**이며 런타임 코드는 없다.

## 문서

| 문서 | 내용 |
|------|------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 컴포넌트 간 계약·인터페이스 |
| [ROADMAP.md](ROADMAP.md) | 마일스톤·착수 조건 |
| [AGENTS.md](AGENTS.md) | 기여자·에이전트 워크플로 |
| [ontology/DESIGN.md](ontology/DESIGN.md) | 논리 온톨로지 |
| [compiler/DESIGN.md](compiler/DESIGN.md) | 컴파일러 |
| [pipeline/DESIGN.md](pipeline/DESIGN.md) | Stage1 |
| [mcp/DESIGN.md](mcp/DESIGN.md) | Stage2 |

## Quickstart

설계 문서만 존재한다. 로컬 실행은 [ROADMAP.md](ROADMAP.md)의 M0a 이후.
