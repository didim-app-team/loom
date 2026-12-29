# ROADMAP.md

loom 수행 계획. 계약 정본은 [ARCHITECTURE.md](ARCHITECTURE.md).

체크리스트: `- [ ]` 할 일 · `- [x]` 완료 · `- [-]` 취소 · `- [~]` 연기.

---

## 결정 로그

| 날짜 | 결정 | 근거 |
|------|------|------|
| 2026-12-27 | 리부트. 이전 코드·Python·Hydra/Puppy 스택을 쓰지 않는다 | 사용자 |
| 2026-12-27 | 런타임은 Rust 백엔드 + React SPA | 사용자 |
| 2026-12-27 | 온톨로지 두 레벨: 하향 도메인 + 상향 스토어 스키마 + 매핑 | 사용자 |
| 2026-12-27 | 테넌트 1, 공통 온톨로지 1, 스토어 N | 사용자 |
| 2026-12-27 | MCP는 백엔드 프로세스에 합친다. Tool + Resource | 사용자 |
| 2026-12-27 | 질의는 OpenCypher 읽기 코어. 가드 후 pushdown·merge | 사용자 |
| 2026-12-27 | 메타데이터 1차 SQLite, 저장소 trait로 PG 확장 | 사용자 |
| 2026-12-27 | SPA: Tailwind, shadcn/ui, TanStack Query, Zustand, RHF+Zod | 사용자 |
| 2026-12-27 | 수집은 DB 중립 ingest-spec, 쓰기 게이트, 스토어 emitter | 사용자 |
| 2026-12-27 | 매핑 PUT이 스토어 핀을 같이 올린다. 내용 변경 시 버전 bump | 계획 검토 반영 |
| 2026-12-27 | 핀 불일치 스토어가 질의 타입을 호스팅하면 부분 결과 없이 실패 | 계획 검토 반영 |
| 2026-12-27 | 스냅샷에 없는 스토어 이름은 warning. 스냅샷은 관측치 | 계획 검토 반영 |
| 2026-12-27 | 읽기 부분 매핑에서 요청 속성 미매핑은 coverage_miss | 계획 검토 반영 |
| 2026-12-27 | 속성 타입에 date/datetime 포함. DISTINCT·count는 M7a | 계획 검토 반영 |
| 2026-12-27 | list_changed는 URI 목록이 바뀔 때만 | 계획 검토 반영 |
| 2026-12-27 | SPA 고도화는 DESIGN 누락·충돌 보호·스냅샷·MSW까지. 그래프는 SVG+dagre. MCP 탐색기·i18n·다크 테마·Playwright·정적 서빙은 이번 트랙 밖 | PRODUCTION_PLAN 검토 |
| 2026-12-27 | 온톨로지 편집은 그래프 캔버스가 메인. 클릭은 인스펙터, 드래그로 관계 추가. 위치는 저장하지 않음 | 사용자 |
| 2026-12-27 | SPA 사이드바는 `테넌트 목록`과 현재 테넌트 페이지(`홈`/`온톨로지`/`스토어`). 그룹·breadcrumb는 표시 이름 | 사용자 |
| 2026-12-27 | 온톨로지 툴바는 탭 줄, 인스펙터는 한 줄 속성·`from`→`to`, 그래프 관계는 화살표 | 사용자 |
| 2026-12-28 | 그래프 DB 적재·쓰기 게이트 실행·스토어 emitter는 범위 밖. ingest-spec 생성 API는 외부 적재용으로 유지 | 사용자 |
| 2026-12-28 | 비정형 인스턴스 추출은 `skills/` CLI. 정본 JSON, CSV 내보내기. dry-run 검증도 CLI. 백엔드·SPA 추출 UI·Argo는 1차 밖 | 사용자 |
| 2026-12-28 | 인스턴스 추출은 스킬이 아니다. `instance-extract/` CLI가 원문을 읽고 온톨로지로 LLM 추출한다 | 사용자 |
| 2026-12-28 | 스토어 kind는 `neo4j`·`memgraph`·`puppygraph`·`hydradb`. 테스트·로컬 fixture는 `memory` | 사용자 |
| 2026-12-28 | 인스턴스 추출 원문 로드는 테넌트 로더. 기본은 텍스트, `dart`는 XML/ZIP 파싱과 코드 칸 규칙 추출 | 사용자 |
| 2026-12-28 | 벡터 DB는 검색 인덱스용 스토어 kind. 적재는 범위 밖. `search_entities`는 `query`가 있을 때만 벡터 후보를 먼저 고르고 Cypher로 조회 | 사용자 |
| 2026-12-28 | 스토어 등록 시 `namespace`로 DB 안의 데이터베이스·그래프·스키마·컬렉션 하나를 고정하고 메타 DB에 저장 | 사용자 |
| 2026-12-28 | 스토어 접속 정보는 등록 화면에서 받고 비밀은 암호화해 메타 DB에 저장. 등록 후 접속 정보와 `namespace` 수정 허용 | 사용자 |
| 2026-12-28 | 첫 라이브 그래프 어댑터는 Neo4j. Bolt 드라이버 `neo4rs`로 패턴 단위 fragment를 실행 | 사용자 |
| 2026-12-28 | Memgraph는 Neo4j와 같은 Bolt 어댑터와 fragment를 쓰고 introspect만 따로 둔다 | 사용자 |
| 2026-12-28 | PuppyGraph도 같은 Bolt 어댑터를 쓰고, 노드 ID는 스토어 속성 `id()`로 매핑한다 | 사용자 |
| 2026-12-28 | HydraDB는 기존 `bolt://` 접속 계약을 유지하고 Bolt 5 드라이버로 접속한다 | 사용자 |
| 2026-12-28 | 첫 벡터 어댑터는 Qdrant. 임베딩 설정은 벡터 스토어마다 둔다 | 사용자 |
| 2026-12-28 | Qdrant 임베딩은 스토어별 OpenAI 호환 API. 엔티티 타입당 벡터 스토어 하나. 타입 구분 payload 필드는 매핑에서 지정 | 사용자 |
| 2026-12-28 | pgvector는 엔티티마다 테이블 하나. 벡터 컬럼은 매핑의 `vector_name` 하나이고, 거리 방식은 인덱스를 따른다 | 사용자 |
| 2026-12-28 | DART 인물 키와 보고자 구분은 `backup/pre-reboot`의 문서 매핑 규칙을 따른다 | 사용자 |
| 2026-12-28 | 컨테이너 이미지는 하나이고 axum이 SPA 정적 파일을 서빙한다. linux/amd64·linux/arm64로 GHCR에 올린다. `instance-extract`는 이미지로 만들지 않는다 | 사용자 |
| 2026-12-29 | OrbStack k8s `loom` 네임스페이스에 단일 이미지로 배포한다. 메타데이터는 PVC의 SQLite이고, `/mcp` 허용 호스트는 `LOOM_MCP_ALLOWED_HOSTS`로 연다 | 사용자 |

순서(구현): **M0 → M1 → M2 → M3 → M4 → M5 → M7a → M6 → M7b**.

---

## 착수 조건

- [x] 이 문서 세트의 계약·폴더·상세 설계 리뷰 반영
- [x] ARCHITECTURE §1 사인오프 (저장소 문서 기준 구현 착수)

---

## M0 — 문서 계약

- [x] 루트·폴더 설계 문서 초안
- [x] 리뷰를 ARCHITECTURE와 각 DESIGN.md에 반영
- [x] ARCHITECTURE §1 사인오프

## M1 — 하향 온톨로지와 메타데이터

- [x] SQLite 스키마·마이그레이션, 저장소 trait, SQLite 구현
- [x] 온톨로지 검증·버전 bump, HTTP GET/PUT/DELETE, YAML import/export, If-Match
- [x] `/validate` dry-run, issues 오류 포맷
- [x] PG 구현은 하지 않음. trait만 유지

## M2 — SPA 온톨로지 편집

- [x] Vite, Tailwind, shadcn/ui, Query, Zustand, RHF+Zod 골격
- [x] 테넌트·엔티티·관계·속성 편집, issues 표시, 저장
- [x] 브라우저에서 편집 흐름 확인

## M3 — 상향 스토어 스키마

- [x] 테넌트에 스토어 복수 등록
- [x] 인메모리 어댑터 introspect
- [x] 첫 라이브 DB 종류 선택 (Neo4j)
- [x] 스키마 스냅샷 저장·조회

## M4 — 매핑

- [x] 스토어별 도메인↔스토어 매핑. PUT이 핀을 같이 갱신
- [x] 버전 핀·미매핑·끝점 검증. 스냅샷 불일치는 warning
- [x] SPA 스토어 목록·매핑 화면
- [x] ingest-spec 생성 API

## M5 — MCP Resource

- [x] `/mcp` Resource: 온톨로지·스토어·스키마·매핑·ingest-spec·스킬
- [x] URI 목록 변경 시 `listChanged` (`subscriptions/listen`)

## M7a — MCP Query Tool 코어

- [x] M7a 파서·가드: MATCH, WHERE, RETURN, DISTINCT, count, ORDER BY, SKIP, LIMIT, $param
- [x] 동일 스토어 pushdown, 경계 bind join, 식별 키 merge
- [x] 핀 불일치·요청 속성 미매핑은 부분 결과 없이 실패
- [x] 파일럿 `WORKS_AT` 조회, 2 스토어 fixture
- [x] 레벨 2 미지원·coverage miss 명시 오류

## M6 — 추출 스킬

- [x] 정형·비정형 원천에서 후보·제안·매핑 초안
- [x] MCP Resource로 현재 정본 읽기, `/validate` dry-run
- [x] 근거 인용, 숫자·날짜·식별자는 결정적 추출

## M7b — MCP Query Tool 확장

- [x] OPTIONAL MATCH, WITH, UNWIND, 단일 스토어 가변 길이
- [x] 교차 스토어 OPTIONAL MATCH는 left outer bind join
- [x] 교차 스토어 가변 길이·교차 스토어 OR는 거부

---

## 이후 (첫 슬라이스 밖)

- [x] SPA 프로덕션 고도화
- [x] 온톨로지 그래프 편집 캔버스 (메인 그래프 + 인스펙터)
- [x] 사이드바 IA: 테넌트 목록 + 현재 테넌트 페이지, 표시 이름
- [x] 온톨로지 편집 UI: 탭 줄 추가 버튼, 인스펙터 가독성, 관계 화살표
- [-] 수집 파이프라인과 쓰기 게이트 실행
- [-] 스토어 emitter (DB별 제약·매핑 산출)
- [x] 비정형 인스턴스 추출 CLI. JSON 정본, CSV 내보내기, 온톨로지 dry-run 검증
- [x] 테넌트 원문 로더. `dart` XML/ZIP을 표 행 텍스트로 바꾸고 코드 칸을 규칙 추출
- [ ] PostgreSQL 메타데이터 백엔드
- [ ] MCP를 별도 바이너리로 분리 (질의 부하·stdio가 필요해질 때)
- [ ] 속성 단위 수직 분할과 null 채움 merge
- [ ] 중복 호스팅 충돌 시 스토어 우선순위
- [x] 벡터 스토어 kind `pgvector`·`qdrant` 등록과 Cypher·coverage 제외
- [x] 스토어 `namespace` 등록과 ingest-spec 반영
- [x] 스토어 접속 정보 입력·암호화 저장·수정
- [x] Neo4j 어댑터 — introspect, `search_entities`, `run_cypher`
- [x] Memgraph 어댑터 — introspect, `search_entities`, `run_cypher`
- [x] PuppyGraph 어댑터 — introspect, `search_entities`, `run_cypher`
- [x] HydraDB 어댑터 — introspect, `search_entities`, `run_cypher`
- [x] Qdrant 어댑터와 `search_entities` 벡터 후보 검색 ([ARCHITECTURE.md](ARCHITECTURE.md) §6.6)
- [x] pgvector 어댑터 — introspect, `search_entities` 벡터 후보 검색
- [x] DART E2E 점검에서 나온 MCP 질의 오류 수정과 조회 편의 문법
- [x] DART 파일럿 점검에서 나온 중간 행 잘림 수정, 조건·정렬 pushdown, 집계 함수, DART 규칙 추출 보강
- [x] 대용량 질의 pushdown 보강 — date 비교, `<>`·`NOT`·`OR`, 집계 함수, `count(DISTINCT)`
- [x] CI Python 테스트 추가와 멀티 아키텍처 컨테이너 이미지
- [x] OrbStack k8s `loom` 네임스페이스 배포

---

## 미결정

- 인증·테넌트 권한. 이후 `/mcp/{tenant_id}` 또는 토큰-테넌트 바인딩
- 속성 타입 배열을 1차에 넣을지
- MCP `resources.subscribe`를 넣을지 (1차는 `listChanged`만)

---

## 진행 규칙

문서 변경 → 테스트 실패 → 구현 → 테스트 통과. 계약은 [ARCHITECTURE.md](ARCHITECTURE.md), 내부는 각 `DESIGN.md`.
