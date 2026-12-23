# AGENTS.md
 
This file provides guidance to AI coding assistants (Claude Code, Codex, Gemini, ...) when working with code in this repository. `CLAUDE.md`와 `GEMINI.md`는 이 파일로의 심볼릭 링크다 — 정본은 `AGENTS.md` 하나.
 
에이전트·기여자가 **무엇을 어디서 읽고 어떻게 실행하는지**만 담는다. 불변 규칙은 [ARCHITECTURE.md](ARCHITECTURE.md), 일정은 [ROADMAP.md](ROADMAP.md).
 
## 1. Documentation layout (문서 용도)
 
각 문서는 하나의 명확한 용도만 가진다. 같은 내용을 여러 문서에 중복하지 않는다. 한쪽을 고칠 때 다른 쪽이 같이 바뀌어야 한다면 잘못 나눈 것이므로 합치거나 한쪽이 다른 쪽을 참조하게 만든다.
 
| 파일 | 용도 | 위치 |
|------|------|------|
| `AGENTS.md` (이 파일, 정본) ← `CLAUDE.md`, `GEMINI.md` 심볼릭 | 수행 방법 + 문서 레이아웃 + 현황 | 루트 |
| `ARCHITECTURE.md` | **계약사항(불변 규칙)** + 컴포넌트 *간* 인터페이스 형태(스키마·레이아웃·이벤트) | 루트 |
| `README.md` | 저장소 방문자용 소개 + 로컬 quickstart | 루트 |
| `ROADMAP.md` | 수행 계획(마일스톤·순서·미결정 항목) | 루트 |
| `<comp>/DESIGN.md` | 컴포넌트 *내부* 설계 + `## Commands` (빌드/실행/테스트) | `compiler/`, `pipeline/`, `mcp/`, `tenants/` |
| `skills/` | 에이전트 skill 정본 (`source-db-analysis`, `source-document-analysis`, `unstructured-ontology-extraction`, `ontology-authoring`, `store-catalog-authoring` 초안) | 루트 — [skills/README.md](skills/README.md) |
| `data/<source>/reports/` | 원천 분석 보고서 (`source-*-analysis` 프로파일·우선순위, `unstructured-ontology-extraction` 후보·추출 명세). 로컬 전용(gitignore) | `data/` |
| `.cursor/skills` | Cursor용 심볼릭 링크 → `skills/` | `.cursor/skills` → `../skills` |
| `tenants/DESIGN.md` | 온톨로지 YAML 스키마·테넌트/스토어 배치 규칙 | `tenants/` |
| `tenants/<id>/ontology.yaml` | 테넌트 Canonical 온톨로지 **SSOT** (`ontology_version` 정본) | `tenants/` |
| `tenants/<id>/stores/<store_id>/catalog.yaml` | 스토어 백엔드·hosts·원천·mappings (논리 온톨로지 아님) | `tenants/` |
| `deploy/SETUP.md` | 배포·로컬 클러스터 런북 (OrbStack M0a) | `deploy/` |
| `deploy/k8s/base/` | M0a Kustomize 베이스 (Hydra/Puppy/puppy-PG) | `deploy/k8s/base/` |
| `deploy/k8s/argo/` | Stage1 Argo Workflows (controller values·WorkflowTemplate·CronWorkflow; Server/UI off) | `deploy/k8s/argo/` |
| `.factory/` | 공장 CD·품질 게이트 (`cd.yaml`, `quality.yaml`) | 루트 |
| `pipeline/Dockerfile` · `.dockerignore` | Argo stage1 이미지 `loom-pipeline` (빌드 컨텍스트 = 루트) | `pipeline/`, 루트 |
| `.github/workflows/pipeline-image.yml` | `main` push 시 `ghcr.io/didim-app-team/loom-pipeline` 빌드·푸시 | `.github/workflows/` |
| `pyproject.toml` | Python 모노레포 루트 (editable `compiler` · pytest) | 루트 |
| `.venv/` | 로컬 가상환경 (gitignore; Commands는 각 `DESIGN.md`) | 루트 |
 
규칙:
 
- **ARCHITECTURE.md §1 (계약) vs §2 이후 (형태).** §1은 "지켜야 하는 규칙(왜)" — 짧고 단정적. §2 이후는 "그 규칙을 구현하는 모양(어떻게)" — 스키마·필드·이벤트 목록. 규칙이 바뀌면 §1을 먼저 고치고 §2 이후를 따라 고친다. 두 부분을 다른 파일로 쪼개면 동기화 부담만 늘어 단일 문서로 둔다.
- **ARCHITECTURE.md vs `<comp>/DESIGN.md`.** ARCHITECTURE는 컴포넌트 *간*, 서브폴더 DESIGN은 해당 컴포넌트 *내부*. 두 쪽에 같은 내용을 적지 않는다.
- **README.md vs ARCHITECTURE.md / DESIGN.md.** README는 **인간 독자**(저장소 방문자·기여자)용이다. 계약·내부 설계는 README에 복사하지 않고 [ARCHITECTURE.md](ARCHITECTURE.md)·`<comp>/DESIGN.md`로 **링크만** 한다. 
- **배포 가능한 패키지·실행 하네스**에는 README를 둘 수 있다 — 해당 디렉터리 **로컬 사용법만**.
- 파일이 새로 생기거나 용도가 바뀌면 위 표를 즉시 갱신한다.
- 배포 런북은 `deploy/SETUP.md`, Kustomize 베이스는 `deploy/k8s/base/`, PR/push CI는 `.github/workflows/ci.yml`. 빈 stub을 만들지 않는다.
 
## 2. 수행 방법 (How we work in this repo)
 
- 계획·설계·구현 변경은 해당 문서를 먼저(또는 함께) 고친다: 계획 변경 → `ROADMAP.md`, 설계·규칙 변경 → `ARCHITECTURE.md`(또는 해당 컴포넌트의 `DESIGN.md`), 워크플로 변경 → 이 파일.
- 코드가 처음 들어오는 컴포넌트는 그 폴더의 `DESIGN.md`를 함께 만들고, 이 파일의 §1 표 또는 `ARCHITECTURE.md` §1 계약사항을 필요 시 갱신한다.
- 컴포넌트에 첫 코드가 들어오면, 해당 폴더의 `DESIGN.md`에 **`## Commands`** 섹션을 추가해 빌드/실행/테스트 방법을 기록한다. 그 전까지는 비워둔다(존재하지 않는 명령을 만들어 적지 않는다).
- 개발은 TDD 방식으로 진행한다. (코드 스켈레톤 -> 테스트 코드 -> 기능 구현)
- **런타임 언어:** `compiler/` · `pipeline/` · `mcp/` 는 **Python 모노레포**. 실행·테스트는 루트 **`.venv`** 를 사용한다 (존재하지 않는 Commands를 DESIGN에 미리 적지 않는다).
- 한국어/영어 혼용을 허용한다. 한 문서 내 일관성만 지킨다(현재 AGENTS/ARCHITECTURE/ROADMAP/DESIGN은 한국어 본문 + 영어 식별자).
 
## 3. Status
 
**M0a–M8** 체크리스트 완료 — 멀티 스토어 테넌트(`tenants/<id>/ontology.yaml` SSOT + `stores/`) 컴파일러·Stage1 파이프라인·MCP 페더레이션 엔진 및 `dart`(`0.4.1`, `hydra`+`puppy`+`loom` PG) 실데이터 적재·ER 모델 보조·교차 스토어 조회·Argo/PVC 운영화 완료 ([ROADMAP.md](ROADMAP.md)).
