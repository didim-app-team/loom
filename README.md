# loom

온톨로지를 정의하고, 여러 그래프 스토어를 매핑한 뒤, 에이전트가 공통 온톨로지로 조회하게 하는 프로젝트다. 비정형 원천에서 인스턴스를 뽑아 JSON/CSV로 내는 CLI도 둔다. 그래프 DB 적재는 범위 밖이다.

- `backend/`: Rust. 메타데이터·HTTP API·MCP
- `frontend/`: React SPA
- `skills/`: 온톨로지 초안 스킬
- `instance-extract/`: 비정형 인스턴스 추출 CLI
- 메타데이터: SQLite (이후 RDB 확장)
- 그래프 인스턴스: 스토어별 그래프 DB

계약은 [ARCHITECTURE.md](ARCHITECTURE.md), 일정은 [ROADMAP.md](ROADMAP.md), 폴더 내부는 각 `DESIGN.md`를 본다.

## 문서

| 문서 | 내용 |
|------|------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 컴포넌트 간 계약·인터페이스 |
| [ROADMAP.md](ROADMAP.md) | 마일스톤·미결정 |
| [AGENTS.md](AGENTS.md) | 기여자·에이전트 워크플로 |
| [backend/DESIGN.md](backend/DESIGN.md) | 백엔드 내부 |
| [frontend/DESIGN.md](frontend/DESIGN.md) | SPA 내부 |
| [skills/DESIGN.md](skills/DESIGN.md) | 스킬 내부 |
| [instance-extract/DESIGN.md](instance-extract/DESIGN.md) | 인스턴스 추출 CLI 내부 |

## Quickstart

백엔드는 [backend/DESIGN.md](backend/DESIGN.md), SPA는 [frontend/DESIGN.md](frontend/DESIGN.md), 스킬은 [skills/DESIGN.md](skills/DESIGN.md), 인스턴스 추출은 [instance-extract/DESIGN.md](instance-extract/DESIGN.md) `## Commands`를 본다.
