# dart / store hydra — PLAN

테넌트 `dart`의 **Hydra 스토어**에서 Open DART 샘플을 검증하는 계획.  
설계: [DESIGN.md](DESIGN.md). 수집 사용법: [data/README.md](../../../../data/README.md).  
형제 스토어(Puppy): [../puppy/PLAN.md](../puppy/PLAN.md).  
루트 계약·일정 문서에는 이 작업을 펼치지 않는다.

## 결정

| 항목 | 내용 |
|------|------|
| 테넌트 | `dart` (`tenants/dart/ontology.yaml` SSOT) |
| 스토어 | `store_id: hydra`, `backend: hydra` |
| 온톨로지 | `tenants/dart/ontology.yaml` `0.4.0` (엔티티 12 · 관계 21, 임원=`OFFICER_OF`; 재무 6타입·관계 6개는 puppy 호스팅) |
| 데이터 | Open DART 정형 JSON + 공시 원문. Hydra Pipeline |
| Puppy | 동일 테넌트 `stores/puppy` (교차 조인·다홉은 MCP M8) |
| `demo` | 단일 hydra store 스모크 테넌트. DART 원천은 `dart` |

## 범위

포함:

- `sources.yaml` 샘플 범위로 Open DART 수집 (`fetch-source`)
- 정형 API → ingest `fields` (규칙 추출)
- 공시 원문 → ingest `text` (LLM 스키마 추출)
- Hydra Stage1: ingest → extract → normalize → ER 밴드 → 관측
- MCP는 테넌트 `dart` 핀 (To-Be: 멀티 스토어; As-Is: hydra 백엔드 단일)

제외:

- PuppyGraph / `puppy-postgres` 적재 (`stores/puppy`)
- Hydra `loom` 인덱스를 Puppy 원천으로 쓰기
- Canonical 확장(재무·Document·날짜 타입) — 필요해지면 테넌트 ontology부터
- 과거 전 기간 대량 수집. 당일 공시 목록·원문은 [today-filings](../puppy/docs/today-filings.md)

## 순서

1. 정형 샘플 유지 — `company` · `exctvSttus` → `Person`/`Organization`/`OFFICER_OF` (`fields`)
2. 비정형 추가 — 오늘 `list.json`으로 `rcept_no`를 고르고 `document.xml` 원문을 `text`에 넣기. 상세: [../puppy/docs/today-filings.md](../puppy/docs/today-filings.md)
3. 추출 경로 C 확인 — 규칙은 `fields` 우선, 원문만 LLM, 실패는 `:PendingReview`
4. ER·Active·관측 — `store_id=hydra` 스코프 (런타임 이전은 M7; As-Is는 구 `tenant_id` 가능)

## 검증

- Pipeline 배치 1회 · pending/Active 관측
- MCP list / search / run_cypher (테넌트 `dart` · ontology `0.1.0`)
