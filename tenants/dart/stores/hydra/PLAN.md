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

## 수집·적재 로드맵 (2026-12-20)

현황: 정형(`company`·`exctvSttus`·`majorstock`·`fnltt`)은 puppy 쪽으로 수집 완료. hydra 전용 데이터(`Security`·`BusinessGroup`·`SUBSIDIARY_OF`·`ABSORBED_BY`·`MEMBER_OF_GROUP`·`AUDITED_BY`·`ISSUED`·`AMENDS`·`CONCERNS_SECURITY`)는 공시 원문에서만 나오며, 원문은 표본 456건·gold 30 트리플뿐이다. `fetch-source`의 `list`·`document.xml` 연결(H0)은 2026-12-20 구현, `catalog.yaml` `mappings`는 비어 있다. 입력 보고서: `data/opendart/reports/opendart-extraction.md`(§3 매핑·§3H gold) · `opendart-profile.md`(우선순위표, 로컬).

| 단계 | 내용 | 완료 기준 (Step → Verify) |
|------|------|--------------------------|
| H0 | `fetch-source`에 `list`(기간·`corp_cls`·`pblntf_ty`)와 `document.xml` ZIP 연결. 이미 받은 `rcept_no`는 건너뛰고(재개), `020`이면 중단·보존 | fixture 테스트(목록 N건→ZIP dump N건, 재실행 시 0건 추가, `020` 중단) 통과 → live 소량 1회 |
| H1 | 결정적 층: D002·E005(코드 매핑, LLM 없음) → `mappings` 작성 → 적재. **완료(2026-12-20): E005(`12020`, 해임 `DSM_*`·선임 `ELC_*`) 121건 + D002(`00634`, 임원 `OFFICER_OF` 직위·등기·선임일·퇴임일 + 주요주주 `PERSON_HOLDS_STAKE`·`HOLDS_STAKE` 역할만, 수량·비율은 puppy 정본이라 제외) 3,713건 수집·적재 완료(Hydra Active 총 7,653 노드·7,278 엣지, `pending_count=0`, 재실행 멱등 확인)** | 표본 대조(교차검산)·compiler definition 통과 → hydra 업로드 후 CQ 질의 |
| H2 | 표 파싱 층: J004·J001·A001~A003(임원·주주·계열·감사 장). 서식별 라벨 사전 | 서식별 표본 5건 이상으로 필드 존재율 확정(3단계 "표본 부족" 해소) |
| H3 | LLM 층: 서술 장·B001·I001 등, 관계 프롬프트 "빠짐없이", pass 자동 + review 검수 큐(`:PendingReview`) | 확대 gold 재평가(pass 정밀도 ≥0.85 목표), 방향·role 오류율 측정 |
| H4 | 개체 통합(ER)·Active 승격·`loom` 인덱스 동기화 | `er-org-gold` 대비 Organization ER 정밀도, puppy 교차 조인(`id_keys` 병합) 확인 |

순서는 H0→H1→H2→H3→H4. H1·H2는 LLM 비용이 없어 먼저 가치를 낸다.

### 결정 필요

| 항목 | 제안 | 이유 |
|------|------|------|
| 수집 범위 | 상장사(`corp_cls` Y·K·N) · 최근 3개월 · 순위 1~7 서식 → 이후 확대 | `list.json`은 `corp_code` 없이 3개월 제한. 호출 한도(일 20,000)를 puppy 수집과 나눠 씀 |
| LLM 모델 | 로컬 `qwen4:35b-a3b-nvfp4`(gold 평가 모델) 유지. `gemma4:e2b-mlx`는 품질 미달 | 청크당 약 16초 → 1만 청크 약 45시간. 범위·샘플링 상한 필요 |
| 중복 호스팅 | D002·D001은 puppy 정형 뷰가 정본, hydra는 원문 확인·`AMENDS` 등 문서 고유 관계만 | 같은 지분 사실이 양 스토어에 이중 집계되는 것을 방지(`canonical_source` 규칙) |
| `mappings` 모양 | **확정(2026-12-20)**: `mappings.documents.<ACODE>.emit[]` — ARCHITECTURE §3. `12020` 작성 완료, Pipeline 해석기는 다음 | ROADMAP 결정 로그 |
