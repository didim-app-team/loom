# ROADMAP.md

loom 수행 계획. 계약 정본은 [ARCHITECTURE.md](ARCHITECTURE.md).

체크리스트(factory `pm-roadmap-sync`): `- [ ]` 할 일 · `- [x]` 완료 · `- [-]` 취소/불필요/won't-do · `- [~]` 연기(임시; 가능하면 대상 `##`로 이동).

---

## 결정 로그

| 날짜 | 결정 | 근거 |
|------|------|------|
| 2026-12-14 | Hydra: 그래프 = Active 정본, Postgres = ER/검색 파생 인덱스(+ Rejected) | ARCHITECTURE §1.12 |
| 2026-12-14 | Active 승격 = 수동; Rejected = `loom` 스키마 테이블; 임베딩 재계산 = 이웃 1홉 | pipeline/DESIGN |
| 2026-12-14 | ER·벡터 파이프라인 = Hydra-only (Puppy 네이티브 벡터·Stage1 ER 없음) | ARCHITECTURE §1.12 |
| 2026-12-14 | Stage1 K8s = **Argo Workflows** (controller + CronWorkflow/WorkflowTemplate). **Argo Server/UI 없음** (`server.enabled=false`); `kubectl` / `argo` CLI. 내구성 = 스텝 재시도 + idempotent MERGE/`run_id` | ROADMAP 결정 |
| 2026-12-14 | Hydra 보조 PG: **`aura` NS 우선** → 없으면 aura 동일 major/CNPG. 객체는 전부 **스키마 `loom`** | ARCHITECTURE §1.13 |
| 2026-12-14 | 작성·배치는 **skill**: `skills/ontology-authoring` · `skills/tenant-provisioning`. 정본=`skills/`, `.cursor/skills`→심볼릭. **설계 미착수** | skills/README.md |
| 2026-12-18 | skill 이름 변경: `tenant-provisioning` → **`store-catalog-authoring`** (범위=store `catalog.yaml` 작성·매핑·`hosts` 배치. 테넌트 생성·배포 아님). 분석 skill `source-db-analysis` · `source-document-analysis` 초안 추가 | skills/README.md |
| 2026-12-18 | dart 지분 변동 정본: **D002**(임원·주요주주 건별 거래) · **D001**(5% 합산 지분율·보유목적·특별관계자). I004·J005는 같은 변동이 D에 있으면 `related_rcept_no` 참조만(집계 제외), **D 매칭이 없으면(비상장 등) J005가 정본**. 매칭 키 = corp_code + 보고자 + 변동일 + 변동주식수. 보고서 단위 수치 = PG `major_stock`·`exec_stock`(D001·D002 API판, `rcept_no` 공유), 건별 거래·특별관계자 내역 = 문서 | tenants/dart/stores/puppy/docs/stake-filings.md |
| 2026-12-18 | 문서 원천의 결정적 매핑(서식·의미 코드·표 열 → 속성) 위치 = **Hydra 스토어 `catalog.yaml` `mappings`**. `ontology.yaml`·`sources.yaml`·pipeline 코드에는 두지 않는다. 작성은 `store-catalog-authoring`. 모양·compiler 산출물은 미결정(아래) | ARCHITECTURE §3·§4 |
| 2026-12-14 | 런타임 코드 = **Python 모노레포** (`compiler/` · `pipeline/` · `mcp/`). 공유 `.venv` / 워크스페이스(패키징은 M1 착수 시). Argo 스텝도 Python 이미지 | ROADMAP 결정 |
| 2026-12-14 | Stage2 MCP 최소 집합 = `list_*` + 통합 **`search_entities`** + **`run_cypher`**(가드·읽기). neighbors/traverse/subgraph **초기 제외**. 무가드 raw·Cypher 쓰기 없음 | ARCHITECTURE §1.6·§6 |
| 2026-12-14 | ARCHITECTURE §1 계약 **합의**(사람 사인오프) | 착수 조건 |
| 2026-12-14 | 파일럿 `backend` = **`hydra`** (Puppy 원천 DB 불필요) | 착수 조건 |
| 2026-12-14 | ER 중간 밴드 유사도 임계 ≈ **0.75** (낮음 밴드는 구현 시 하한만 분리) | 미결정→확정 |
| 2026-12-15 | ER 낮은 밴드 하한 = **0.55** (`ER_LOW_SIMILARITY`); mid=`[0.55,0.75)`→Pending, `<0.55`→`loom.rejected` | 미결정→확정 |
| 2026-12-15 | 인덱스 sync watermark = `(updated_at, source_version)` 사전식; 부분 실패 시 cursor 이후만 replay (idempotent existing meta skip) | ARCHITECTURE §5.5 · pipeline `index_sync` |
| 2026-12-14 | 파일럿 온톨로지 세트 = **M0 착수 조건**으로 이동 (M0a 게이트에서 제외) | ROADMAP 게이트 |
| 2026-12-14 | 임베딩 = Ollama **`embeddinggemma-2:270m-mxfp8-text`**, 차원 **768** (`halfvec(768)`) | 미결정→확정 |
| 2026-12-14 | Hydra 추출 = **C**: 규칙(결정적 필드) + Ollama LLM 스키마 추출(`format` JSON) + normalize/가드. Active 직행 금지(실패→`:PendingReview`). 1차 LLM = 로컬 `gemma4:e2b-mlx` | 미결정→확정 |
| 2026-12-14 | M0a 인프라 스모크 = **K8s (OrbStack)** + `deploy/k8s/base` (compose 폐기) | ROADMAP 게이트 |
| 2026-12-15 | 파일럿 최소 세트 = **entities** `Person`·`Organization` (`id_keys=[ext_id]`, props `string` only) · **relationship** `WORKS_AT` (`Person`→`Organization`). Document 등 확장·`date`/`datetime`/`string[]`는 필요 시 이후 마일스톤 | ARCHITECTURE §3 · ontology/pilot.yaml |
| 2026-12-15 | 파일럿 Canonical YAML = **`ontology/pilot.yaml`** (`ontology_version: "0.1.0"`). `examples/minimal.yaml`은 미러 | ARCHITECTURE §1.2·§3 · ontology/DESIGN.md |
| 2026-12-15 | M1 속성 타입 `date`/`datetime`/`string[]` = **연기**. 파일럿 props는 `string` only; Canonical에 해당 타입이 필요할 때 ontology·compiler 동시 확장 | ontology/pilot.yaml · ticket e00ae304 |
| 2026-12-18 | **멀티 스토어 테넌트:** tenant=스토어 묶음+온톨로지 SSOT(`tenants/<id>/ontology.yaml`); Hydra/PG 격리=`store_id`(`tenant_id` 컬럼/속성 폐기; catalog `tenant_id`는 선택 메타); MCP=테넌트 핀+교차 조인·다홉 엔진(UNION-only 금지); dart=hydra+puppy 2-store; demo=hydra 1-store | ARCHITECTURE §1 |
| 2026-12-18 | `ontology_version` SSOT=`tenants/<id>/ontology.yaml`; store catalog·MCP/Pipeline 핀은 완전 일치, 불일치=compile/기동 거부 | ARCHITECTURE §1.10·§7 |
| 2026-12-18 | 교차 조인=`id_keys`(복합 허용); 중복 `hosts`=양쪽 조회 후 `id_keys` 병합; `hosts.priority` Defer | ARCHITECTURE §1.14 |
| 2026-12-19 | **dart 온톨로지 0.2.0 채택**: 엔티티 6(`Person`·`Organization`·`Security`·`CorporateEvent`·`Filing`·`BusinessGroup`) · 관계 15, `WORKS_AT` → `OFFICER_OF` 대체. 사람·법인 둘 다 주체인 관계는 `PERSON_*`/`ORG_*`로 분리(`from`/`to` 단일 엔티티 제약), 추출 어휘 이름은 `extract_hints.aliases`. puppy는 `OFFICER_OF`(`dart.officer_of`)만 호스팅, 나머지는 hydra. demo는 0.1.0 유지 | tenants/dart/ontology.yaml · skills/ontology-authoring |
| 2026-12-20 | **dart 온톨로지 0.3.0 채택**: Organization에 `stock_code`·`jurir_no`·`bizr_no`·`induty_code`·`acc_mt` 추가, Person `ext_id` 주석을 `keys.py` 규칙으로 정정(PG 분석 G1·G2). 재무 6타입(집계/상세)은 view·`line_id` 구현과 함께 **0.4.0**으로 분리 채택. puppy `Organization` 매핑의 신규 컬럼은 파이프라인 적재 구현 시 추가 | tenants/dart/ontology.yaml · data/opendart/reports/opendart-db.md |
| 2026-12-20 | puppy `Organization` 원천 = **`dart.corp_master`** (`ext_id`←`corp_code`, `name`←`corp_name`, `stock_code`←`stock_code`). 전체 기업이 라이브에 있고 재무 view `corp_code`와 키가 같다. `dart.organizations`는 샘플 로더의 `officer_of` FK용으로만 남는다 | tenants/dart/stores/puppy/catalog.yaml |
| 2026-12-20 | **dart 온톨로지 0.4.0 채택**(추가만): 재무 집계 `BalanceSheet`·`IncomeStatement`·`CashFlow`(복합 id `corp_code·year·report_code·fs_div`)·상세 `…Line`(`ext_id`=`line_id`), 관계 `REPORTS_*`·`HAS_*_LINE` — 모두 puppy 호스팅(`fs_*_summary`·`fs_*_line`). 지분 엣지 `contract_ratio`, 참여 엣지 `ratio_change`·role `보고자`, 지분변동 = `CorporateEvent{kind=지분변동}`(적재는 후속) | tenants/dart/ontology.yaml · tenants/dart/stores/puppy/catalog.yaml |
| 2026-12-20 | PG 정형 원천의 임원·지분·공시(G4~G6)와 지분변동 이벤트는 **puppy**가 호스팅: `corp_profile`·`exec_stock`·`major_stock` 위 일반 view(`pipeline.opendart.graph_views`). `Filing`·`CorporateEvent`·지분 엣지는 hydra(문서 추출)와 중복 호스팅 — 조회 시 `id_keys` 병합(§1.14) | tenants/dart/stores/puppy/docs/graph-views.md |
| 2026-12-20 | puppy `Organization` 원천을 `corp_master` 직접 → **`dart.organization_v`**(`corp_master` + `corp_profile` LEFT JOIN, G1 속성 정규화)로 변경 — CQ-31(업종·시장 비교)이 `induty_code`·`org_kind`를 요구. 개황 수집은 상장사 → 재무 보유사 → 나머지 순 | tenants/dart/stores/puppy/docs/graph-views.md |
| 2026-12-20 | dart 재무(`fs_*`)는 **집계/상세 분리**: 집계=재무제표 1장 노드(손익·재무상태·현금흐름별, 주요 계정=속성, 값은 보고된 합계 행 그대로; 원천=파이프라인이 갱신하는 materialized view), 상세=재무 1행 노드(`fs_*` 원본+적재 시 `line_id`). `Organization –REPORTED→ 집계 –HAS_LINE→ 상세`, puppy 매핑. 속성 확정은 온톨로지 반영 시 | data/opendart/reports/opendart-db.md |
| 2026-12-20 | **문서 매핑 모양 확정**: hydra `catalog.yaml` `mappings.documents.<ACODE>.emit[]`(엔티티·관계 항목, `each` 행 반복, `${doc/val/text}` 보간). compiler는 검증 후 별도 산출물 `document_mappings`로 발행(`extract_schema`와 분리). 표 파서 서식은 H2에서 확장 | ARCHITECTURE §3·§4 |
| 2026-12-21 | **코드 없는 서식(H2) 매핑 모양**: 같은 서식 항목에 `labels`(라벨→다음 셀) · `tables`(장 `section` · 머리글 `header`로 표 선택, ROWSPAN/COLSPAN 펼침, `columns` 머리글→가상 코드, `skip` 합계 행, `amount_unit` 단위 배수 — 단위가 한 종류가 아니면 null)를 두고 가상 코드로 셀을 만들어 기존 `emit` 그대로 사용. 첫 적용 J004(`80621`) 기업집단 소속·채무보증 | ARCHITECTURE §4 |
| 2026-12-21 | **J001 라벨 공유 매핑**: 대규모내부거래 하위 서식 30여 종은 라벨 카드형이라 `labels`에 번호 무시·대체 라벨 목록·물리 셀 기준·서식 수준 `amount_unit`과 `${date.*}`·`${doc.form_name}`을 더해 앵커 하나로 공유. 거래 = `CorporateEvent{kind=서식명, event_date=이사회의결일, amount}` + 보고자·거래상대방 참여(온톨로지 0.4.0 결정 "참여자 2곳 이상 → 이벤트 노드" 유지). 상품·용역거래(`80702`·`80703`, 표형)는 다음 단계 | ARCHITECTURE §4 |
| 2026-12-20 | **Hydra 물리 식별 = 정수 id 어댑터**: HydraDB v0.6.0(실측·문서)은 노드를 정수 `id`로만 식별 → `hydra_load_templates`를 `UNWIND … MERGE (n {id: row.id}) SET n:Label, n.<prop>=row.<prop>` 형태로 변경, 물리 `id`=안정 해시(노드 `store_id`·라벨·`id_keys`, 엣지 `store_id`·타입·양끝 id), 논리 키는 속성으로 유지. 배포 이미지 `hydradb:0.6.0` 고정(0.5.0 스토어 비호환 → 새 스토어). `:PendingReview` 이관은 미결 | ARCHITECTURE §4 |
| 2026-12-23 | **`:PendingReview` 이관**: 본그래프와 같은 정수 id 배치 MERGE(`id`=`H(store_id, PendingReview, fingerprint)`, `payload`=JSON 문자열), `hydra_load`가 적재 때 함께 기록. ER Pending(`identity_ambiguous`)은 계약대로 Postgres `loom` — 별도 단계 | ARCHITECTURE §4 |
| 2026-12-21 | **dart 온톨로지 0.4.1**(추가만): Person `corp_code` 속성 + `er_distinct_by`에 추가 → 회사가 다르면 다른 Person으로 적재(이름·생년월 같아도 자동 병합 안 함, 회사 간 동일인 연결은 검수). 근거: Person ER 보류 293건 중 284건이 다른 회사·같은 이름 | pipeline/DESIGN H4-6 |
| 2026-12-18 | 구 모델 `backend: both` / “테넌트당 백엔드 1·교차 다홉 초기 제외” = **won't-do** → M5–M8 멀티 스토어로 대체 | ROADMAP M5–M8 |
| 2026-12-18 | MCP 페더레이션 세부: 조인·시드 = `id_keys` 속성 맵(`search_entities.keys`; `id` 문자열 파싱 조인 금지) · 중간행 상한 초과 = `intermediate_limit_exceeded`(부분 결과 없음) · 예약 params(`store_id`/`bindings`/`tenant_id`) = `reserved_param` · filters+query → query 드롭, `eq` 외 = `unsupported_filter_operator` · OPTIONAL = left bind join · descriptors에 `id_keys`/properties/관계 endpoint 포함 | mcp/DESIGN §6–§9 · pipeline/DESIGN MCP 소비 계약 |
| 2026-12-18 | MCP Cypher: **① loom Core IR** (MATCH/WHERE/WITH/RETURN 중심 + 명시적 reject)로 분할·병합·unparse 계약 먼저; ANTLR/Scala front-end 비기본. **②** DART·테넌트 쿼리셋에서 미지원 비율↑ 또는 파서 지연 병목 시 Rust 파서+PyO3. **③** MCP 전체 Rust는 M8 이후 안정화 단계에서만 검토 | mcp/DESIGN §2.1 · M8 |
| 2026-12-27 | **그래프 조회 엔진을 자체 Overgraph로 교체.** 1단계 PuppyGraph 대체(정형 PG 가상 그래프). 2단계 HydraDB까지 같은 엔진으로 대체. Overgraph는 내부 개발물이라 Cypher·인덱서·배포를 loom 계약에 맞게 고친다. ARCHITECTURE §1.4·§1.9의 `hydra`\|`puppy` 제품 고정은 컷오버 때 바꾼다. Hydra 대체 시 Active 정본을 PG 테이블로 둘지 Overgraph에 쓰기 경로를 둘지는 2단계 착수 때 정한다 | 사용자 목표 · ../overgraph |
| 2026-12-27 | **DART 적재 정본 = `loom` NS `puppy-postgres` schema `dart`.** HydraDB·PuppyGraph 배포를 제거한다. Stage1 Argo는 OpenDART API·일괄파일을 유형별 테이블로만 넣는다. 공시 ZIP은 파일로 두고 1차 적재에서 파싱하지 않는다. 그래프 오버레이(Overgraph)는 PG 테이블이 쌓인 뒤 | 사용자 · OpenDART 정형 API 우선 |
| 2026-12-27 | **공시 원문은 `document.xml` ZIP을 파싱해 PG에 넣는다.** Argo는 `list.json` → ZIP 수신 → 섹션·매핑 행 적재. DS002 회사별 API 스텝(`reports`)은 일일 DAG에서 뺀다. `corpCode`·재무 일괄 ZIP은 유지 | 사용자 |
| 2026-12-27 | **공시 ZIP은 표를 트리플로 바꾸지 않고 `filing_table`·`filing_cell`에 원문 격자로 저장한다.** dart-insight·kstock-for-llm과 같이 섹션/표/셀을 보존하고, 온톨로지 투영은 이후 조회로 미룬다 | 사용자 · dart-insight |
| 2026-12-18 | Core IR visitor: `LIMIT`>`MAX_LIMIT` → **캡**(reject 아님); bare `*` → `*1..MAX_DEPTH`; 쓰기/CALL은 parse `unsupported_cypher`; As-Is `cypher.py` 위임은 engine 착수 시 | mcp/DESIGN §5 · §14.1 |

순서(구현): **M0a → M0 → M1 → M2∥M3 → M4 → M5 → M6 → M7 → M8**.

---

## 착수 조건

설계·파일럿 합의. **이 섹션의 열린 항목이 모두** 닫힌 뒤 M0a로 간다. (파일럿 온톨로지 세트는 M0 게이트 — M0a 불필요.)

- [x] ARCHITECTURE §1 계약 합의 (테넌트 단일 백엔드, mapping 테넌트 분리 포함) — 2026-12-14 사인오프
- [x] 파일럿 테넌트 `backend` = `hydra` (Puppy 원천 DB 해당 없음)
- [x] 격리 정책 문서화: Hydra `tenant_id` + `:PendingReview` (ARCHITECTURE §1.11) — 결정 로그 반영
- [x] Hydra ER/벡터 인덱스 정책 문서화 (§1.12–13): aura NS PG 우선·스키마 `loom`, Active 수동 승격, Rejected=`loom` 테이블, 1홉 재임베딩 — 결정 로그 반영

---

## M0a — 로컬 인프라 스모크 (K8s / OrbStack)

**Kustomize** (`deploy/k8s/base`)로 HydraDB + PuppyGraph (+ 필요 시 Postgres)를 **OrbStack** 클러스터에 기동; 샘플 Cypher/`schema` 배포 1회 성공. compose 경로 없음. 온톨로지 세트 미확정이어도 진행 가능.

- [x] `deploy/k8s/base`로 HydraDB 기동·헬스 (OrbStack)
- [x] 동일 베이스로 PuppyGraph 기동·헬스
- [x] Postgres — `aura` NS `aura-pg`에 스키마 `loom` 생성 (+ Puppy 시드용 `puppy-postgres`)
- [x] 샘플 Cypher(Hydra MERGE/MATCH) + Puppy `schema` 배포 1회 성공 (`deploy/k8s/base/smoke.sh`)

---

## M0 — 파일럿 Canonical YAML + demo catalog

compiler 입력 가능한 논리 온톨로지 + 테넌트 `backend`/mappings.

**M0 착수 조건:** 파일럿 최소 entities / relationships 세트 확정 후에만 Canonical YAML을 고정한다.

- [x] 파일럿 최소 entities / relationships 세트 확정 — `Person`·`Organization` + `WORKS_AT` (2026-12-15 결정 로그)
- [x] 파일럿 Canonical YAML (`ontology/pilot.yaml`, `ontology_version: "0.1.0"`)
- [x] demo `tenants/<id>/catalog.yaml` (`backend: hydra`, mappings 빈 값 — Puppy 불필요) — 2026-12-15
- [x] ARCHITECTURE/examples와 정합 확인 — §3 예제 = `ontology/pilot.yaml` = `ontology/examples/minimal.yaml` (`0.1.0` · Person·Organization·WORKS_AT); `ontology/check_pilot_alignment.py` (2026-12-15)

---

## M1 — `compiler/` TDD

golden: extract/hydra 템플릿(복합 `id_keys`·`tenant_id`) / puppy_schema / mcp descriptors; `backend`별 산출물 분기. **Python 모노레포** 패키징(루트 `pyproject`/워크스페이스 + `.venv`) 골격 포함.

- [x] Python 모노레포 골격 (`compiler` 패키지 · pytest · `.venv` · Commands 기록)
- [x] 임의/`복합` `id_keys` 파라미터 바인딩 일반화
- [x] `tenant_id`를 hydra 템플릿·descriptors에 반영
- [x] `pending_review_policy`에 `identity_ambiguous` 포함 (스키마/`validation`과 분리 — ARCHITECTURE §5.4)
- [x] `backend: hydra` → extract_schema + hydra_load_templates + mcp descriptors
- [x] `backend: puppy` → puppy_schema.json + mcp descriptors (extract/hydra 미생성)

---

## M2 — `pipeline/`

Hydra: 추출·ER 밴드·reason별 pending·Active MERGE·Postgres 인덱스 동기화. Puppy: schema 배포만. 오케스트레이션: Argo Workflows(UI 없음).

- [x] Hydra: ingest → extract → normalize → 스키마/검증 pending 경로
- [x] 스키마/`validation` → Hydra `:PendingReview`; ER Pending/`identity_ambiguous` → Postgres `loom` (저장 위치 혼용 금지)
- [x] 노드 텍스트 + 1홉 관계 텍스트 임베딩 → Postgres `loom` 파생 인덱스
- [x] ER: `id_keys` 우선 → (이름 등) → 컨텍스트 임베딩; **hard conflict 시 병합 금지**(벡터만으로 Active 병합 금지)
- [x] 중간 밴드 `identity_ambiguous`(Pending), 낮은 밴드 Rejected(`loom` 테이블)
- [x] 인덱스 동기화 메타 `source_version` / `updated_at` — 실패 시 replay 가능
- [x] PG: aura NS 우선 · 없으면 aura 동버전 · 스키마 `loom`만
- [x] Active 수동 승격; 확정분만 Hydra 일괄 `MERGE` 후 인덱스 동기화
- [x] 수동 승격·거절용 최소 CLI/스크립트 (`:PendingReview` · `loom.er_pending` 조회/처리 — 리뷰 UI 전까지 사용)
- [x] 이웃 1홉 변경 시 재임베딩; Puppy 경로에 ER/벡터 없음
- [x] Puppy: `puppy_schema.json` + catalog 배포만
- [x] Argo Workflows controller + CronWorkflow/WorkflowTemplate (server/UI 비활성)

---

## M3 — `mcp/`

인스턴스 1:1 핀; 온톨로지-가드 Cypher; `loom` 노드 검색; 단일 그래프 백엔드.

- [x] MCP 인스턴스 = `tenant_id` 1 + `ontology_version` 1 + `backend` 1
- [x] 통합 `search_entities` — 내부 라우팅: `query`→`loom`(Hydra) / `filters` exact→그래프; 응답 스키마 통일
- [x] `run_cypher` — 읽기 전용, 라벨/관계 허용 목록·Hydra `tenant_id` 가드; depth/limit 상한
- [x] 무가드 raw Cypher·쓰기 거부 경로 테스트
- [x] Puppy: `loom` 경로 없음(exact/그래프만) 명시

---

## M4 — 테넌트 E2E

선택한 모드로 Pipeline→MCP 스모크 (인프라는 M0a K8s 베이스 재사용).

- [x] 파일럿 테넌트 모드로 Pipeline 배치 1회 — `pipeline.batch.run_pilot_batch_once` (demo catalog · hydra · pilot ontology 0.1.0); oneshot Workflow + `loom-pipeline` SA
- [x] 동일 핀으로 MCP 조회 스모크 — `mcp.query_smoke.run_pilot_mcp_query_smoke` (demo/0.1.0/hydra · list · search query+filters · run_cypher)
- [x] run_id / pending·Active 관측 카운트 확인 — `pipeline.batch.summarize_batch_observation` + `verify_observation_run_ids` (run_id stamp · reason별 pending · Active)

---

## M5 — 멀티 스토어 계약·디렉터리 골격

문서·레이아웃만. 런타임 compiler/pipeline/mcp 코드 변경 없음(As-Is 단일 백엔드 유지 가능).

- [x] ARCHITECTURE §1–§7: tenant/store · `store_id` 격리 · ontology SSOT · MCP M5/M8 상태
- [x] ROADMAP 결정 로그 + M5–M8 체크리스트 (본 섹션)
- [x] ontology/compiler/pipeline/mcp DESIGN + AGENTS 레이아웃·Status
- [x] `tenants/dart/ontology.yaml` + `stores/hydra|puppy/` (dart-puppy 흡수); `tenants/demo` 단일 hydra store
- [x] 루트 `ontology/` 패키지 해체 — 스키마 규칙→`tenants/DESIGN.md`, 정합 스크립트→`tenants/check_ontology_alignment.py`

## M6 — compiler 멀티 스토어

- [x] 입력: `tenants/<id>/ontology.yaml` + `stores/*/catalog.yaml` — `compiler.load.load_tenant` / `TenantInputs` (2026-12-18)

- [x] 스토어 `ontology_version` ≠ SSOT → compile 실패 — `load_tenant` 핀 검사 (2026-12-18)
- [x] 스토어별 산출물(`store_id`·`backend`) + 테넌트 단위 `mcp_tool_descriptors`(스토어 목록·`hosts`) — `compile_tenant` / `artifact_root(store_id)` (2026-12-18)
- [x] descriptors에 `entities{type: {id_keys, properties, filterable}}` · `relationships{type: {from, to, properties, default_direction}}` (MCP가 온톨로지 YAML을 직접 읽지 않도록) — `mcp_entity_descriptors` / `mcp_relationship_descriptors` (2026-12-18)
- [x] 온톨로지 검증: 이름 정규식 · 예약어(`store_id`/`tenant_id`/`bindings`, `PendingReview`) · `id_keys` required · `filterable` ⊆ properties — `validate_ontology` (2026-12-18)
- [x] `hosts` 검증: ⊆ 온톨로지 · 관계 호스팅 ⇒ 양 끝 entity 호스팅 · 전 타입 최소 1 스토어 · Puppy 호스팅 타입마다 mappings — `validate_store_hosts` / `validate_hosts_coverage` (2026-12-18)
- [x] hydra `extract_schema` 범위 = 스토어 `hosts`; `artifact_root`에 `store_id` 필수; 출력 정렬(결정적) (2026-12-18)
- [x] hydra 템플릿 스코프 키 = `store_id` (구 `tenant_id` 속성 바인딩 제거) — `id_keys` MERGE `$store_id` (2026-12-18)
- [x] golden / pytest 갱신 — `compiler/tests/goldens` + `test_compile_goldens` (demo/dart/`store_id`·복합 id_keys) (2026-12-18)

## M7 — pipeline · Argo · `loom` → `store_id`

- [x] 배치 메타·MERGE·`:PendingReview`·`loom` PK/스코프 = `store_id` (2026-12-18)
- [x] `IndexSyncCursor` 스코프 = `store_id` (2026-12-18)
- [x] `loom.nodes.id_keys` (jsonb) — MCP `search_entities.keys` 원천 (2026-12-18)
- [x] Active 노드에 `id_keys`·적재 props를 그래프 속성으로 기록 (MCP exact/bind 전제) (2026-12-18)
- [x] dart 교차 스토어 키 정합: Hydra `opendart.fetch` ↔ Puppy `opendart.pg` 동일 `ext_id` 규칙 테스트 (2026-12-18)
- [x] Argo WorkflowTemplate/Cron 파라미터(`store_id` 추가)·문서 경로 `tenants/<id>/stores/<store_id>/` (2026-12-18)
- [x] fetch/opendart 등 예시 경로·CLI를 새 레이아웃에 맞춤 (2026-12-18)
- [x] 관련 테스트 갱신 (실 데이터 재적재는 별도 운영) (2026-12-18)

## M8 — MCP 페더레이션 엔진

**전제 (①):** openCypher **Core IR** + 명시적 reject 가드로 **분할·병합·unparse 계약**을 먼저 고정한다. 정규식 가드/`cypher.py` As-Is는 Core IR로 교체. ANTLR·Scala front-end·전체 스펙 AST 직접 rewrite는 기본 경로 아님 — [mcp/DESIGN.md](mcp/DESIGN.md) §2.1.

- [x] Core IR 스키마: MATCH · OPTIONAL MATCH · WHERE · WITH · RETURN · UNWIND(최소) · 비교/논리식 · `$param`/리터럴; 노드마다 `to_cypher()`
- [x] 파서: 좁은 렉서+재귀하강(또는 동등) → Core IR; 미지원 구문 → `unsupported_cypher` **명시적 reject** (부분 파싱으로 조용히 통과 금지)
- [x] 온톨로지 가드 = Core IR visitor (라벨·관계·속성 ⊆ 온톨로지; 쓰기/CALL 등 reject; LIMIT/depth 주입)
- [x] `mcp/engine`: Core IR 위 동일 스토어 푸시다운 · 경계 bind join · `id_keys` 해시 조인·다홉; 조각별 `to_cypher()` 후 스토어 실행
- [x] UNION-only 교차 결과 금지; 도구 진입점은 엔진만 호출
- [x] 중복 `hosts` → 양쪽 조회 후 `id_keys` 병합·중복 제거; 중간 결과 limit/배치
- [x] 투영: `BindingRow.props` 유지 + `Plan.output_slots` → RETURN 별칭 records
- [x] `max_intermediate_rows` 초과 → `intermediate_limit_exceeded` (부분 결과 없음)
- [x] 예약 params `store_id`/`bindings`/`tenant_id` → `reserved_param`; OPTIONAL = left bind join(빈 키·미매칭 시 왼쪽 유지)
- [x] `search_entities`: 응답 `keys` 필수 · filters+query → query 드롭 · `eq` 외 → `unsupported_filter_operator` · 필터 속성 ∉ `id_keys`∪`filterable` → `ontology_guard_rejected`
- [x] `cypher_ir/parse.py` 첫 픽스처 8종 ([mcp/DESIGN.md](mcp/DESIGN.md) §14.1)
- [x] MCP 핀 = tenant + ontology_version; store catalog 핀 불일치 시 기동 거부
- [x] 계약 테스트: 단일 스토어 round-trip · 2-store bind join · reject 목록 · dart fixture (`test_m8_contract_round_trip_bind_reject_dart.py`)
- [x] (관측) DART/테넌트 쿼리셋 **미지원 비율·파서 지연** 기록 — ② 전환 트리거 입력 (`mcp/cypher_ir/observe.py` · `test_parser_queryset_observe.py`)

---

## 이후 (Defer)

- [~] `skills/ontology-authoring/` — 테넌트 `ontology.yaml`(`tenants/<id>/ontology.yaml` SSOT) 작성·검증·제안. 초안 + `onto_check.py` (2026-12-19). dart 0.4.0 채택 완료 ([skills/README.md](skills/README.md))
- [~] `skills/store-catalog-authoring/` — store catalog·매핑·백엔드 배치 (경로=`tenants/<id>/stores/<store_id>/`). 초안 (2026-12-20, dart 0.4.0 puppy 배치 절차 기반; 데이터 검증 `scripts/catalog_check.py`)
- [ ] **분석·추출 skill 규모 확장** (착수 조건: 유형당 표본 ~100건 수집 시. 근거: 102건 측정 — 도구 2~3초·~170MB, LLM 후보 청크 2,274개 → 4,600건이면 ~10만 청크·입력 1.25억~2.5억 토큰)
  - [ ] 표본 **포화 기준**: 문서 추가 시 새 코드·라벨 수 곡선(`code_inventory`) — 0에 수렴하면 중단
  - [ ] 필수/선택 키 기준(존재율 임계, 원본·정정 분리 집계)
  - [ ] `--enums` 값 상한 초과 시 생략 건수 표시·상한 옵션화
  - [ ] 매핑 → 실행 가능한 **교차검산 검증기**(전 문서 통과율·실패 목록) — 수작업 검산 대체
  - [ ] `chunk_plan --sample N --seed`(5단계 유형당 청크 상한)
  - [ ] 도구 JSONL 스트리밍 쓰기(메모리 상한)
  - [ ] 7단계 전수 추출 전 5단계 표본으로 청크당 비용 측정
- [~] `hosts.priority` / 스토어 우선순위 강제 (기본은 중복 hosts 병합)
- [~] 적응형 bind join 배치 크기 (FedX식; M8은 `bind_batch_size` 고정 100)
- [-] 구 모델 `backend: both` / 테넌트당 단일 백엔드·교차 다홉 초기 제외 — won't-do (M5–M8로 대체)
- [~] `search_entities` exact filters의 부분 일치·범위 (`query`/`loom` 경로와 별개)
- [~] `get_neighbors` / `traverse` / `get_subgraph` 단축 도구 (필요 시)
- [~] 추가 Puppy 커넥터
- [~] ER Pending Active 승격·Rejected 검토 UI (스키마 `pending_review` 승인 UI 포함)
- [~] Puppy 원천 옆 외부 벡터 시드 (Stage1 밖, 필요 시)
- [~] 온톨로지 기반 Action 레이어 — API 단일화 (테넌트 ontology에 논리 액션, store/테넌트 바인딩에 엔드포인트·`secret_ref`, `compiler`→`mcp_tool_descriptors`, `mcp/` 가드 실행; 읽기 전용 `run_cypher`와 분리)
- [~] 속성 타입: `date` / `datetime` / `string[]` — 테넌트 ontology에 필요해질 때 ontology 스키마·compiler 동시 확장 (파일럿 `string` only)
- [~] **MCP 파서 ②:** Core IR 유지 + Rust openCypher(또는 동등) 파서 → IR 하향, PyO3 바인딩 — 트리거: 실 DART/테넌트 쿼리셋에서 미지원 비율이 높거나 파서 지연이 병목일 때 ([mcp/DESIGN.md](mcp/DESIGN.md) §2.1)
- [~] **MCP ③:** engine/MCP 런타임 **전체 Rust** 재작성 — M8 안정화 **이후**에만 검토 (①·②로 계약이 굳은 뒤)

---

## M9 — DART를 puppy-postgres에 적재 (그래프 DB 제거)

HydraDB·PuppyGraph를 내리고, OpenDART 정형을 `puppy-postgres` schema `dart`에만 넣는다. 조회 엔진은 M10.

- [x] ARCHITECTURE·Argo·배포를 PG 적재 경로로 맞춘다
- [x] `list.json` → `dart.filings`, 정기보고 DS002(`exctvSttus`·`hyslrSttus`·감사의견·타법인출자) → 유형 테이블
- [x] `document.xml` ZIP 수신·파싱 → `dart.filing_document` · `filing_section` · `filing_table` · `filing_cell`
- [x] Argo `loom-puppy-stage1`에서 Hydra MERGE·PuppyGraph schema 배포를 빼고 PG 스텝만 돌린다
- [x] Argo DAG를 `filings` → `documents` → `parse-filings`로 바꾸고 `reports`를 뺀다
- [x] `deploy/k8s/base`에서 hydradb·puppygraph를 제거하고 puppy-postgres만 남긴다
- [x] 클러스터에서 Hydra·Puppy 일일 워크플로를 정리하고 graph DB 파드를 삭제한다

## M10 — Overgraph 조회 (PG 적재 이후)

M9 테이블 위에서 Overgraph가 읽기 전용 가상 그래프를 제공한다. Hydra 문서 추출 그래프를 PG로 옮길지, Overgraph에 쓰기 경로를 둘지는 착수 때 정한다.

- [x] Overgraph indexer CLI가 Postgres 타깃을 연다 (`--target-postgres` 또는 `--config`)
- [x] dart `organization_v`·`person_v`·`officer_of_v` 매핑 + CSC 세대 빌드 (키 중복·고아 0)
- [x] Bolt 1-hop: 아이지넷 `01728167` `OFFICER_OF`가 SQL과 같이 대표이사 2행
- [ ] Overgraph Cypher를 MCP Core IR 쪽으로 확장: 노드 단독 MATCH, bind, 관계 속성, `OPTIONAL MATCH`/`WITH`
- [ ] compiler가 dart catalog → Overgraph 매핑 산출, Stage1이 indexer
- [ ] MCP 클라이언트를 Overgraph 질의 표면으로 교체
- [ ] Overgraph가 `dart.filing_*` 원문 테이블을 읽게 매핑

---

## 미결정

평문 목록(sync 티켓 대상 아님). 확정 시 결정 로그 또는 해당 `##` 체크리스트로 옮긴다.

- ~~파일럿 도메인 온톨로지 세트~~ → 결정 로그 (`Person`·`Organization` + `WORKS_AT`; 테넌트 `ontology.yaml`)
- ~~비정형 추출기~~ → 결정 로그 (**C**: 규칙 + Ollama LLM 스키마 + 가드; `gemma4:e2b-mlx`)
- ~~속성 타입 확장 여부 (`date` / `datetime` / `string[]`)~~ → 결정 로그 (M1 연기; Canonical 필요 시 재개)
- 추출 LLM 운영 수치(temperature·배치 크기·타임아웃) · 전용 NER 전처리 추가 여부(초기 제외)
- ~~임베딩 모델·차원~~ → 결정 로그 (`embeddinggemma-2:270m-mxfp8-text` / 768)
- ~~멀티 스토어·`store_id`·ontology SSOT·교차 조인~~ → 결정 로그 (2026-12-18)
- ~~MCP Cypher 파서 전략 (Core IR ① → Rust/PyO3 ② → 전체 Rust ③)~~ → 결정 로그 (2026-12-18)
- `skills/ontology-authoring` · `store-catalog-authoring` 범위·형태 (입력원, 검증을 CI/compiler로 승격할지)
- Action 레이어 세부 정책 (고위험 액션 승인/`dry_run` 정책, 실행 전 그래프 엔티티 존재 검증 여부)
- ② 전환의 수치 임계(미지원 % · p95 파서 ms) — 쿼리셋 확보 후 결정 로그로 옮김
- ~~문서 매핑의 모양과 compiler 산출물~~ → 결정 로그 (2026-12-20)
- **추출 근거 필드**(`evidence_quote`·`chunk_id`)를 추출 payload에 넣을지 — 인용 게이트의 전제 ([ARCHITECTURE.md](ARCHITECTURE.md) §5.3)
- 문서 추출 그래프(구 Hydra Active)를 PG 테이블로 이관할지, M10에서 ZIP/API 재수집할지 (M10 착수 조건)

---

## 진행 규칙

문서 변경 → (구현 착수 후) 테스트 실패 → 구현 → 테스트 통과. 계약은 [ARCHITECTURE.md](ARCHITECTURE.md), 컴포넌트 내부는 각 `DESIGN.md`.

- **current:** 위에서 첫 `- [ ]`가 있는 `##`만 factory sync 대상.
- **완료:** `- [x]` · **취소:** `- [-]` · **연기:** `- [~]` 후 가능하면 대상 마일스톤으로 이동.
- sync는 ROADMAP을 고치지 않는다. 체크 상태는 사람이 갱신한다.
