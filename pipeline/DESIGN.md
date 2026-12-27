# pipeline — DESIGN

Stage1 적재 **내부** 설계. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §5·§1.12.

## 상태

| 시점 | 내용 |
|------|------|
| **M5** | 계약·경로 문서만 (레이아웃 골격). |
| **M7** | 배치 메타·MERGE·`:PendingReview`·`loom` PK/`IndexSyncCursor` = **`store_id`** (완료). `loom.nodes.id_keys` jsonb → MCP `search_entities.keys` (완료). Active 그래프에 `id_keys`·적재 props 기록 (완료). dart 교차 스토어 `ext_id` 규칙 테스트 (`opendart.keys`, fetch↔pg) (완료). Argo `store_id` 파라미터·`tenants/<id>/stores/<store_id>/` 경로 (완료). fetch/opendart 등 CLI·예시 기본 경로 = 새 레이아웃 (완료). 관련 테스트 갱신·픽스처 오프라인 회귀 (완료; 실 데이터 재적재는 별도 운영) |

저장소(Hydra/PG) 데이터 모델·PK에서 `tenant_id` 컬럼/속성은 폐기하고 `store_id`로만 격리한다. 카탈로그 YAML의 `tenant_id`는 소속 표기용 메타데이터이며 생략 가능(있으면 디렉터리 `tenants/<id>`와 일치).

M7 계약 잠금 (코드 이전 전 확정):

- [x] 조인·바인딩 SSOT = `id_keys` 속성 맵 (아래 「MCP 소비 계약」)
- [x] `BatchMeta.store_id` 필수 · 커서/관측/Argo 스코프 = `store_id`
- [x] 교차 스토어 `id_keys` 값 네임스페이스 동일 (dart = Open DART 식별자)

## 역할

**스토어** `backend`에 따라 Hydra 적재(ER·임베딩 동기화 포함) 또는 Puppy schema 배포를 수행한다. 에이전트 검색·교차 스토어 조인은 하지 않는다(그건 MCP M8).

## MCP 소비 계약 (읽기 측 가정)

MCP 엔진([mcp/DESIGN.md](../mcp/DESIGN.md) §6·§8·§9.2)이 bind join·투영을 할 수 있도록 Stage1이 보장하는 것.

1. **조인 키 = `id_keys` 속성 맵.** `{ext_id: "…"}`처럼 온톨로지 속성명 → 값. 순서 튜플(`BindingTuple`)은 entity `id_keys` 순서로 만든다. `entity_stable_id`(`Label:v1:v2…`)는 `loom.nodes` PK·로그용이며 **파싱해 조인하지 않는다** — 값에 `:`가 들어갈 수 있다(dart Person `ext_id = corp_code:이름:생년`).
2. **Active 그래프 속성.** Hydra Active 노드에는 `store_id`·온톨로지 `id_keys`·적재 props를 **그래프 속성으로** 기록한다. 키가 `loom.nodes`에만 있고 그래프에 없으면 MCP exact/bind가 불가하다.
3. **`loom.nodes.id_keys`.** 인덱스 행은 `id_keys` 맵(jsonb)을 함께 둔다. `HydraLoomClient`는 이 컬럼으로 `search_entities` 응답 `keys`를 채운다(`id` 파싱 없음).
4. **검색 표면 = Active만.** `loom_search` 조회 조건 = `(store_id, status='Active', label?)`. ER Pending·Rejected·`:PendingReview`는 MCP에 노출되지 않는다.
5. **교차 스토어 키 네임스페이스** (규칙 정본: [tenants/DESIGN.md](../tenants/DESIGN.md) 「교차 조인」). Stage1은 원천별 추출·적재에서 이 규칙을 지킨다.  
   dart: `Organization.ext_id` = DART `corp_code` (8자리 문자열, 앞 0 유지); `Person.ext_id` = `{corp_code}:{nm}:{birth}`. Hydra(`opendart.fetch`)와 Puppy(`opendart.pg`)가 같은 규칙을 쓴다 — 구현 SSOT `pipeline.opendart.keys` · 테스트 `test_dart_cross_store_ext_id`.

## 패키지

공통 Stage1은 `pipeline/src/pipeline/*.py`. 원천 어댑터는 `pipeline/src/pipeline/<source>/`.  
스토어 차이는 `tenants/<tenant_id>/stores/<store_id>/` catalog·`sources.yaml`이고, 코드 폴더를 테넌트/스토어로 나누지 않는다.
| 위치 | 역할 |
|------|------|
| `pipeline/*.py` | Hydra/Puppy 경로, ER, Argo, 공통 fetch 진입 |
| `pipeline/opendart/` | Open DART. Hydra ingest=`fetch`, Puppy PG 적재=`pg` |

## 모드별 경로

### 스토어 `backend: hydra`

```mermaid
flowchart TD
  Fetch[Fetch_source]
  In[Ingest]
  Ext[Extract]
  Norm[Normalize_Validate]
  SchemaSplit{Schema_or_validation}
  Embed[Embed_node_plus_1hop]
  ER[Entity_resolution]
  Active[Hydra_Active_MERGE]
  ErPending[ER_Pending_Postgres]
  Rejected[Rejected_DB]
  SchemaPending[PendingReview_Hydra]
  SyncIdx[Sync_Postgres_index]
  Fetch --> In --> Ext --> Norm --> SchemaSplit
  SchemaSplit -->|unknown_or_validation| SchemaPending
  SchemaSplit -->|ok| Embed --> ER
  ER -->|allow_merge| Confirm
  ER -->|mid_band| ErPending
  ER -->|low_band| Rejected
  ErPending -->|manual_promote| Confirm
  Confirm[ConfirmedActive] --> Active --> SyncIdx
```

1. Fetch-source(`tenants/<tenant_id>/stores/<store_id>/sources.yaml`) → Ingest → Extract → Normalize(`id_keys`, 타입)
2. 스키마/검증 실패 → Hydra `:PendingReview` (`unknown_*` / `validation_failure`)
3. 통과분 → 임베딩(노드 텍스트 + 1홉 관계 텍스트) → ER 밴드 분류
4. **확정분**(`confirm_from_er` / `confirm_manual`)만 Hydra Active 일괄 `MERGE` 후 Postgres 인덱스 동기화 (`pipeline.active`)
5. ER Pending은 Active를 오염시키지 않음. **Active 승격은 수동** (`confirm_manual` / `pipeline.review` CLI)
6. Rejected는 **`loom` 스키마 별도 테이블**에 보관 (파일 아님)
7. 그래프·`loom` 스코프 키 = **`store_id`** (`tenant_id`는 배치 관측 메타만)

### Extract (Hydra) — 확정: 경로 C

| 단계 | 역할 |
|------|------|
| 규칙 | 이메일·ID·고정 필드·템플릿 등 **결정적** 값 (`extract_hints`/매핑). 가능하면 LLM보다 우선 |
| Ollama LLM | 비정형 문장 → `extract_schema` 정렬 JSON. **`format`(JSON Schema)** + temperature 0. 1차 모델: `gemma4:e2b-mlx` |
| Normalize/가드 | 타입·`id_keys` 검증. 환각·키 누락·unknown 타입 → **`:PendingReview`**. LLM 결과를 Active에 직행 금지 |

**LLM 과업(H3, `pipeline.llm_extract`):** ingest 행 `fields._llm`(ARCHITECTURE §4 LLM 과업 항목)이 있으면 규칙 추출 대신 과업 추출기(`task_llm`)가 `text`에서 목적어 목록(이름 + `fill` 속성)을 Ollama `format`으로 닫아 받는다. 과업에 `from_keys`가 없으면 양끝 과업으로 항목마다 `from_name`·`to_name`을 받는다. 게이트 통과분은 관계 + 목적어 엔티티(`ext_id` = 정규화 이름), 미통과분은 `evidence_review` pending. 과업 추출기가 없으면 그 행은 아무것도 만들지 않는다(결정적 적재와 분리). 적재 전 물질화 CLI(`python -m pipeline.llm_extract`)는 과업 행을 일반 ingest 행(엔티티·관계)과 `fields._review` 행으로 바꿔 쓰고 나머지 행은 그대로 둔다 — 목적어 이름 키를 `org_identity`로 `corp_code`에 맞춘 뒤 `hydra_load`하기 위함이고, `_review` 행은 Extract에서 `evidence_review` pending이 된다. 1차 모델 `qwen4:35b-a3b-nvfp4`(스킬 측정 기준).

전용 NER 전처리는 초기 제외(필요 시 Defer). Puppy 경로에는 Extract 없음.

### 스토어 `backend: puppy`

```mermaid
flowchart TD
  In2[Ingest_or_Trigger]
  Deploy[Puppy_schema_catalog_deploy]
  In2 --> Deploy
```

- 추출·Hydra 적재·ER·임베딩·`pending_review` **없음**
- 정형 원천 테이블 적재(`pipeline.opendart.pg` → `puppy-postgres` schema `dart`) 후 `puppy_schema.json` + catalog secret 주입·배포
- 구현: `assert_puppy_no_er_vector` → `inject_catalog_jdbc`(`secret_ref`→`jdbc`) → `puppy_schema_payload`(envelope 제거) → `deploy_puppy_schema`(`PuppySchemaPoster.post_schema`). compiler 산출물의 `secret_ref`만 받고 JDBC는 배포 시 주입. live HTTP/시크릿 드라이버는 포트로 두고 테스트는 fake.
- PuppyGraph 네이티브 벡터 검색 없음 → Stage1에서 외부 벡터 인덱스도 만들지 않음

## 엔티티 해석 (ER) — Hydra만

판정은 벡터 유사도만으로 끝내지 않는다. 권장 순서(`pipeline.er`):

1. `id_keys` 정확 매칭(동일 label) → Active 병합 (`active_merge`, `match_via=id_keys`)
2. 이름 등 어휘 후보(동일 label · 비어 있지 않은 `name` 정규화 일치). 단 `extract_hints.er_distinct_by` 속성(예: `birth_ym`)이 양쪽에 있고 다르면 **다른 개체**라 후보에서 제외한다(충돌 아님 → 신규 Active)
3. 컨텍스트 임베딩 코사인 유사도 + 타입(label) 일치. 밴드 임계: 상한 ≈ **0.75** (`ER_HIGH_SIMILARITY`), 하한 **0.55** (`ER_LOW_SIMILARITY`) — ROADMAP 결정 로그
4. **hard conflict** — 이름 일치 또는 고밴드(`score >= 0.75`) 임베딩이 기존 Active를 가리키지만 `id_keys`가 다르면 **Active 병합 금지** (`hard_conflict` → `identity_ambiguous` / ER Pending). 벡터만으로 충돌을 덮어 Active MERGE 하지 않는다.
5. **중간 밴드** (`0.55 <= score < 0.75`) → `mid_band` / `identity_ambiguous` → Postgres ER Pending (`make_er_pending`)
6. **낮은 밴드** (`score < 0.55`, 임베딩 후보 존재) → `rejected` / `low_similarity` → **`loom.rejected`** (`make_rejected`)
7. 임베딩 후보 없음 → `unmatched` (신규 Active 후보)

| 밴드 | 결과 | 보관 |
|------|------|------|
| 확정 (`id_keys` 일치; 또는 충돌 없는 확정분) | Active | Hydra 본그래프 + Postgres 인덱스 `status=Active` |
| hard conflict / 중간 | ER Pending (`identity_ambiguous`) | Postgres `status=Pending` (Active 그래프 미반영). 승격 **수동** |
| 낮음 / 수동 거절 | Rejected | **`loom.rejected`** (그래프 Active 미반영) |

**모델 보조 (H4-3, `pipeline.er_assist`):** 결정적 통일 뒤에도 남는 같은 이름·다른 `id_keys` 쌍(`er_distinct_by`로 가려지지 않는 것)을 로컬 Ollama 모델이 판정해 `{same|different|unsure, reason}`과 근거 문맥(속성·이웃 관계)을 검수 큐 파일(`er_review.jsonl`) 또는 live `loom.er_pending.candidate_scores[*].llm_assist`(`--loom-dsn` + `--hydra-url`)에 붙인다. 판정은 **제안일 뿐 그래프·ER 결과를 바꾸지 않는다** — 자동 병합·승격 금지(스킬 측정: LLM 자동 병합 정밀도 0.86, 검수 큐 전용 1.00). 프롬프트는 "오직 입력에 주어진 이름·식별자·맥락만 근거로 삼고 사명 변경·인수·합병 같은 외부 지식을 추측하지 말 것, 기본은 다르다로 두되 분명히 같을 때만 same", 근거는 한국어, 파싱 실패·확신 낮음은 `unsure`. 타입별 도메인 규칙은 온톨로지 `extract_hints.er_judge_hint`를 덧붙인다(예: Person — 여러 회사 겸직은 흔하므로 소속이 다르다는 것만으로 다른 사람이라 하지 않음).

**적재 전 식별자 통일 (H4-2, dart 전용 `pipeline.opendart.org_identity`):** Organization `ext_id`가 서식마다 `corp_code`·법인등록번호(13자리)·`<구분>:<사업자번호>`·정규화 이름으로 갈려 같은 회사가 다른 노드가 되므로, 적재 전 ingest 행(엔티티 `ext_id`·관계 끝점)을 회사개황(`corp_code`↔`jurir_no`↔`bizr_no`↔이름)으로 `corp_code`로 치환한다. 우선순위 `jurir_no` → `bizr_no` → 키 자체 → 정규화 이름이고, 한 `corp_code`로만 풀릴 때만 치환하며 이름이 둘 이상을 가리키면 그대로 둔다(ER 보류·모델 보조 대상). **그래프 기존 키 참조(H4-4, `--known-from-hydra`):** 회사개황에서 이름이 `corp_code` 여럿을 가리키면 그중 그래프에 이미 노드가 있는 것이 하나뿐일 때 그 키로, 회사개황으로 못 푼 이름 키 Organization은 Hydra에 이미 있는 같은 정규화 이름의 식별자 키(`corp_code`·법인등록번호·`<구분>:<사업자번호>`)가 하나뿐이면 그 키로, 생년월 없는 Person `corp_code:이름:`은 같은 회사·같은 이름의 기존 Person이 하나뿐이면(후보가 여럿이어도 생년월이 모두 같으면 원천 표기 공백 차이로 보고 공백 없는 키) 그 키로 치환한다. 다른 회사 동명인·후보 둘 이상은 그대로(보류). **영문 약자 읽기(H4-4):** 정규화 이름이 회사개황·그래프 어디와도 정확히 안 맞으면, 양쪽 이름의 1–4자 영문 덩어리를 알파벳 글자 이름(`s`→에스, `k`→케이 …, 한 방향)으로 바꾼 읽기 키로 같은 규칙(하나로만 풀릴 때)을 한 번 더 적용한다(`sk온`↔`에스케이온`, `LG유플러스`↔`엘지유플러스`). 찾는 이름 전체가 영문이면(`boa`·`kist`·`ge`) 같은 약자를 쓰는 다른 회사로 잘못 이어지므로 쓰지 않는다. 5자 이상 영문 낱말(`kakao`)과 고유 영문 표기(`S-OIL`↔`에쓰오일`)는 다루지 않는다. **식별번호 대조(H4-5):** 회사개황에 있는 `corp_code`로 정해진 Organization 행에는 빠진 `jurir_no`·`bizr_no`를 회사개황 값으로 채우고, 온톨로지 `er_distinct_by: [jurir_no, bizr_no]`로 이름이 같아도 번호가 양쪽에 있고 다르면 다른 회사로 본다(동명 법인, ER 보류 아님). 회사개황으로 못 푼 `<구분>:<사업자번호>`는 그래프에 같은 숫자의 사업자번호 키가 하나뿐이면 구분 글자가 달라도 그 키로 바꾼다(구분은 보고서 분류일 뿐 번호가 식별자). **Person 키 정리(H4-6):** Person `ext_id`(엔티티·관계 끝점)의 이름 구간을 정규화 이름으로 바꾸고(`정 관 영`·`한덕희(*)`·`정현철주1)` → `정관영`·`한덕희`·`정현철`, 생산 경로와 무관하게 한곳에서), 키 앞 구간 `corp_code`를 Person 속성 `corp_code`로 채운다. 온톨로지 `er_distinct_by`에 `corp_code`가 있어 **회사가 다르면 다른 Person**으로 적재한다(키 설계 그대로; 회사 간 동일인 연결은 모델 보조·검수 몫, 자동 병합 금지). 생년월 없는 키의 치환 대상은 그래프 기존 키뿐 아니라 같은 입력 행과 `--known-ingest`로 준 다른 ingest 파일의 생년월 있는 Person도 포함한다.

## 임베딩·Postgres 파생 인덱스 — Hydra만

역할: 식별 조회·후보군 추론. **그래프가 정본**, Postgres는 파생 투영(두 번째 쓰기 원천 아님).

### 인스턴스·스키마

1. **우선**: `aura` NS의 기존 PG(CNPG `aura-pg` + pooler DSN)에 연결
2. **없으면**: aura와 **동일 major 버전·CNPG 계열**로 설치한 뒤 연결
3. 모든 loom 객체는 **`CREATE SCHEMA loom`** 아래만 (`search_path`/`loom.*`). aura 앱 스키마·테이블과 섞지 않음
4. Rejected는 **`loom.rejected`** (파일·별도 클러스터 아님). ER Pending은 `loom.nodes.status='Pending'` (+ 선택 `loom.er_pending`)

해석 구현: `pipeline.pg_target.resolve_pg_target(AuraPgObservation)` (`ARCHITECTURE` §1.13).

| `mode` | 조건 | 결과 |
|--------|------|------|
| `reuse_aura` | `aura` NS `aura-pg` Ready + pooler host | host=`aura-pg-pooler.aura.svc…`, db=`aura`(또는 obs), `schema`/`search_path`=`loom` |
| `install_cnpg` | aura 미Ready/부재 | `loom` NS `loom-pg` CNPG 설치 플랜; image=obs 또는 `AURA_COMPAT_IMAGE`(major 핀); host=`loom-pg-rw.loom.svc…` |

- `qualify_loom_table` / `assert_loom_table` — `public.*`·aura 앱 스키마 등 비-`loom` 한정자 거부
- `loom_schema_ddl()` — `CREATE SCHEMA IF NOT EXISTS loom;` 만 (앱 객체 생성 없음)

재계산 트리거: 노드 변경 또는 **이웃 1홉** 변경 시 해당 노드(및 정책상 이웃) 재임베딩.  
구현: `collect_reembed_ids` / `reembed_affected_entities` — 변경 entity ∪ 1홉 이웃(및 `changed_relationships` 양끝)만 `only_ids`로 재임베딩; context는 전체 스냅샷으로 구성. Puppy는 `assert_puppy_no_er_vector` + index/reembed `backend='hydra'` 가드로 ER/벡터 경로 없음.  
일일 배치에서 1홉 텍스트는 당 배치의 관계 후보/직전 Active 스냅샷을 쓰며, Active MERGE 이후 인덱스를 맞춰 다음 배치에 반영한다.

### 인덱스 동기화 메타 · replay (`pipeline.index_sync`)

`loom.nodes` 행의 `source_version` / `updated_at`(ARCHITECTURE §5.5)로 **스토어**(`store_id`) watermark(`IndexSyncCursor`)를 둔다.

- `plan_index_sync` — cursor·기존 행 메타보다 뒤처진 upsert는 skip; 메타 누락은 `IndexSyncError`
- `apply_index_sync` — writer 성공분만 cursor 전진; 부분 실패 시 `failed_at_id` + 성공 watermark 유지
- `replay_index_sync` — 같은 입력·cursor로 잔여만 재적용 (완료 후 noop)

### `loom.*` DDL

정본 = `pipeline.loom_pg.LOOM_DDL`(`IF NOT EXISTS`, 아래와 같은 모양). pgvector는 DB 공용 확장으로 `public` 스키마에 둔다(슈퍼유저 설치, 기존 `loom` 설치본은 `ALTER EXTENSION vector SET SCHEMA public`). 앱은 `search_path`에 기대지 않도록 타입·연산자를 `public.halfvec(768)`·`OPERATOR(public.<=>)`로 명시한다. 적용 절차는 [deploy/SETUP.md](../deploy/SETUP.md).

임베딩: Ollama `embeddinggemma-2:270m-mxfp8-text`, 차원 **768** (`embed_model_key`에 모델명 기록). MCP `search_entities`의 `loom` 경로는 기본 `status='Active'`.

PK/스코프 = `store_id` (M7).

```sql
CREATE SCHEMA IF NOT EXISTS loom;

-- Active + ER Pending (검색·시드)
CREATE TABLE loom.nodes (
  store_id         text        NOT NULL,
  id               text        NOT NULL,
  label            text        NOT NULL,
  id_keys          jsonb       NOT NULL,   -- {속성명: 값}; MCP keys/BindingTuple 원천
  name             text,
  status           text        NOT NULL
                   CHECK (status IN ('Active', 'Pending')),
  embedding        halfvec(768),
  embed_model_key  text,
  context_text     text,
  source_version   text,
  run_id           text,
  ontology_version text,
  fingerprint      text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (store_id, id)
);

CREATE INDEX nodes_store_status_label_idx
  ON loom.nodes (store_id, status, label);
CREATE INDEX nodes_store_name_idx
  ON loom.nodes (store_id, name);
-- CREATE INDEX nodes_embedding_hnsw ON loom.nodes
--   USING hnsw (embedding halfvec_cosine_ops) WHERE status = 'Active';

-- Rejected 전용
CREATE TABLE loom.rejected (
  store_id         text        NOT NULL,
  id               text        NOT NULL,
  label            text        NOT NULL,
  name             text,
  reason           text        NOT NULL,
  score            float8,
  payload          jsonb,
  matched_id       text,
  source_version   text,
  run_id           text,
  ontology_version text,
  fingerprint      text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (store_id, id, created_at)
);

-- (선택) ER Pending 검토 메타
CREATE TABLE loom.er_pending (
  store_id         text        NOT NULL,
  id               text        NOT NULL,
  reason           text        NOT NULL DEFAULT 'identity_ambiguous',
  candidate_scores jsonb,
  run_id           text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (store_id, id),
  FOREIGN KEY (store_id, id) REFERENCES loom.nodes (store_id, id)
);
```

## `pending_review` (스키마·검증, Hydra)

| 필드 | 설명 |
|------|------|
| `fingerprint` | idempotent 키 |
| `reason` | `unknown_type` \| `unknown_relationship` \| `validation_failure` |
| `raw_type` / `payload` | 원본 후보 |
| `run_id`, `store_id`, `ontology_version`, `source_id`, `created_at` | 메타 (`tenant_id`는 배치 로그용일 수 있음; 그래프 속성 아님) |

재처리:
- `unknown_*` → 테넌트 ontology YAML 확장 → 버전 bump → compiler → 재처리 잡
- `validation_failure` → `extract_hints` 보강 후 재추출, 또는 수동 보정 후 재투입

격리: `:PendingReview` + `store_id`. 폐기 없음.  
`identity_ambiguous`는 위 ER Pending 경로(Postgres)이며 Hydra `:PendingReview`와 저장 위치를 섞지 않는다.

## Hydra 적재

- 행에 `store_id`를 싣고 `id_keys`·적재 props를 그래프 속성으로 `SET` (`entity_graph_props`; MCP exact/bind 전제). 템플릿 형태는 compiler/DESIGN §2
- Active 노드·엣지 일괄 배치 `MERGE` (재실행 안전) — 구현: `pipeline.active.plan_active_merge`. 물리 `id`는 `compiler.id_keys.physical_id`, 같은 배치 안 중복 `id`는 비-null 속성을 병합한 뒤 속성 집합이 같은 것끼리 묶어 한 배치(batch 키 = 라벨, 여러 집합이면 `라벨#n`). HydraDB 제약(`client_query_batch_items` ≤ 1,024 포함)은 ARCHITECTURE §4 「Hydra 물리 식별」. 실행기: `pipeline.hydra_client`(HTTP `/v1/graphs/<id>/query`, 기본 청크 1,000행)
- **확정분만** MERGE: ER `allow_active_merge` → `confirm_from_er`; Pending → `confirm_manual`. 미확정·Rejected 거부
- `merge_confirmed_then_sync`: MERGE writer 성공 후에만 `apply_index_sync`; MERGE 실패 시 인덱스 전진 없음
- 인덱스 레코드 id는 확정 entity_id 집합의 부분집합이어야 함
- 배치 크기·타임아웃은 self-host 한도에 맞춤

## 관측

`run_id`, `store_id`(스코프), `tenant_id`(소속 메타), `ontology_version`, `backend`, Active/ER-Pending/Rejected/스키마-pending(reason별)/실패 카운트, 임베딩 재계산 건수.  
검증: `pipeline.batch.summarize_batch_observation` + `verify_observation_run_ids` — run_id stamp · reason별 schema-pending · Active/ER/Rejected 카운트.

## Hydra pre-ER (M2 첫 체크)

패키지: `pipeline` (`pipeline/src/pipeline/`). compiler `extract_schema`만 소비(Canonical YAML 직접 해석 금지).

| 모듈 | 역할 |
|------|------|
| `fetch_source` | `sources.yaml` 원천 수집 → `ingest.jsonl` (`source_id`·`text`·`fields`). `type: opendart`는 `pipeline.opendart.fetch`. 당일 `list`·`document.xml`은 계획만 — [today-filings.md](../tenants/dart/stores/puppy/docs/today-filings.md). 키는 `secret_ref` env만 |
| `opendart.fetch` | Open DART `company`·`exctvSttus` → ingest 문서 |
| `opendart.doc_mapping` | 문서 원문 → `mappings.documents`(ARCHITECTURE §3) 행. XML은 `parse_filing`(ElementTree), XML 파싱에 실패한 거래소 HTML(xforms)은 `parse_html_filing`(stdlib `html.parser`로 `TABLE/TR/TD` 트리만 재구성, 키 = `<title>` 서식명, 정정 표 제외) |
| `opendart.pg` | Open DART 정형 → `puppy-postgres` schema `dart` upsert. Hydra `loom` 아님. `--corp-master`는 `corpCode.xml` ZIP → `dart.corp_master` ([corp-master.md](../tenants/dart/stores/puppy/docs/corp-master.md)). `--corp-profile`은 `company.json` → `dart.corp_profile`, 하루 상한·이어받기 ([corp-profile.md](../tenants/dart/stores/puppy/docs/corp-profile.md)) |
| `opendart.filings` | `list.json` → `dart.filings` (`rcept_no`) ([filings.md](../tenants/dart/stores/puppy/docs/filings.md)) |
| `opendart.filing_docs` | `document.xml` ZIP 수신(`--download`)·파싱(`--parse`) → `dart.filing_zip` · `filing_document` · `filing_section` · `filing_table` · `filing_cell` ([zip-filings.md](../tenants/dart/stores/puppy/docs/zip-filings.md)) |
| `opendart.reports` | 정기보고 DS002. 일일 Argo에는 없음 ([reports.md](../tenants/dart/stores/puppy/docs/reports.md)) |
| `opendart.stake` | 지분공시 `majorstock`·`elestock` → `dart.major_stock`·`dart.exec_stock`. 상장사 회사 1회 호출, 진행표 `dart.stake_fetch`로 이어받기, 응답 JSON dump 재사용 ([stake-filings.md](../tenants/dart/stores/puppy/docs/stake-filings.md)) |
| `opendart.fnltt` | 재무정보 일괄다운로드 ZIP/TXT → `dart.fs_bs`·`fs_is`·`fs_cf`·`fs_sce`. 슬라이스 교체 `COPY`, 생성일자 같으면 건너뜀. 끝에 비상장 `corp_code`를 확장 계정 접두어 `entity{corp_code}_`와 수동 alias 표(`fnltt-corp-alias.csv`)로 채움. 1차 `--apply-kubectl`만 ([fnltt-bulk.md](../tenants/dart/stores/puppy/docs/fnltt-bulk.md)) |
| `ingest` | `source_id`·`text`·결정적 `fields` → `IngestDocument` |
| `extract` | 규칙(`extract_hints` 별칭·fields, 공유 관계 별칭은 `(from, to)` 타입으로 구분·정본명 우선) 우선 + `LlmExtractor` 포트(실 Ollama는 후속) |
| `normalize` | `unknown_type` / `unknown_relationship` / `validation_failure` → pending |
| `pending` | fingerprint + `:PendingReview` write-intent (`hydra_load_templates.pending_review`) — 스키마/`validation`만 |
| `storage_route` | `pending_review_policy` → `pending_review` \| `er_pending`; 혼용 시 `StorageMixError` |
| `er_pending` | `identity_ambiguous` → Postgres `loom.nodes`(Pending) + `loom.er_pending` upsert intent (Cypher 없음) |
| `loom_pg` | `loom.*` DDL 정본(`LOOM_DDL`, `python -m pipeline.loom_pg ddl`) · `upsert_er_pending(conn, records)` — `loom.nodes`는 Pending 행만 갱신(Active 강등 없음), `loom.er_pending`은 그 노드가 Pending일 때만 · `upsert_active_index(conn, records)` — Active 노드·`halfvec(768)` 임베딩을 `loom.nodes`에 멱등 반영(`review:*` 수동 결정 `run_id` 보존, 해소된 `er_pending` 정리) · `clear_resolved(conn, store_id, ids)` · 검수 결정 `list_er_pending` / `promote_er` / `reject_er` / `fetch_er_decisions` |
| `rejected` | 낮은 밴드/`low_similarity` → Postgres `loom.rejected` insert intent (Cypher·`loom.nodes` 없음) |
| `hydra_load` | 소스 무관 Hydra 적재: ingest → `run_hydra_pre_er` → ER(같은 라벨·이름 후보를 Hydra에서 조회, `resolve_entity`) → 확정분 `plan_active_merge` → `apply_plan`. id_keys 일치는 물리 id 동일이라 MERGE가 곧 병합, 이름 같고 id_keys 다르면 `identity_ambiguous`로 `er_pending.json`에 기록하고 적재·의존 엣지 제외. 임베딩 밴드는 후보 임베딩 없이는 동작하지 않음(후속). CLI `python -m pipeline.hydra_load` (`--dry-run`, `HYDRA_URL`, `HYDRA_AUTH_TOKEN`, `--llm-model`이면 LLM 과업 추출), 산출 `hydra_load.json`·`er_pending.json`·`pending_review.jsonl`(로컬 사본). `--dry-run`이 아니면 `pending_review`(스키마·검증·`evidence_review`)를 Hydra `:PendingReview`에 MERGE(`hydra_client.apply_pending_review`, fingerprint 기준 멱등), `--loom-dsn`(기본 env `LOOM_PG_DSN`)이 있으면 ER 보류를 `make_er_pending`(id = `Label:id_keys`, `candidate_scores` = 충돌 노드·판정)으로 `loom_pg.upsert_er_pending`, 이번에 Active로 확정된 개체는 `loom_pg.clear_resolved`로 예전 보류 해소 |
| `hydra_path.run_hydra_pre_er` | ingest→extract→normalize + 선택 `er_pending_inputs` (ER·Active MERGE 없음) |
| `embed` | `EMBED_MODEL_KEY` / `EMBED_DIM=768` · `Embedder` 포트 · `OllamaEmbedder`(`POST /api/embed` 단건·배치) · `embed_text` / `embed_texts` 차원 검증 |
| `loom_index` | 노드 텍스트 + 1홉 관계 텍스트 → `context_text` → 임베딩 → `loom.nodes` upsert intent (`storage=loom_index`); `collect_reembed_ids` / `reembed_affected_entities`; CLI `python -m pipeline.loom_index` (`--sync-hydra`로 Hydra Active 노드 → Ollama 임베딩 → `loom.nodes` Active 동기화) |
| `puppy_path` | Puppy Stage1: `assert_puppy_no_er_vector` + `inject_catalog_jdbc` / `deploy_puppy_schema` (schema/catalog; ER/임베딩 없음). CLI: `python -m pipeline.puppy_path` |
| `index_sync` | upsert 메타 `source_version`/`updated_at` 필수 · store cursor watermark (`store_id`) `(updated_at, source_version)` · 부분 실패 후 `replay_index_sync`로 잔여만 재적용 · existing meta로 idempotent skip |
| `pg_target` | aura NS PG Ready→reuse; 아니면 동 major CNPG install 플랜; 스키마/`search_path`/`loom.*`만 |
| `er` | Active 후보 대비 `id_keys`→이름→임베딩 밴드 판정; hard/mid → Pending, low → Rejected; 벡터만 Active 병합 금지 |
| `active` | `confirm_from_er` / `confirm_manual` → `plan_active_merge`(hydra_load_templates UNWIND) → `merge_confirmed_then_sync`(MERGE 성공 후에만 `index_sync`) |
| `review` / `review_cli` | `:PendingReview`·`loom.er_pending` 조회/승격/거절 최소 CLI (리뷰 UI 전). 저장소 혼용 금지 · promote=`confirm_manual` + clear-intent · reject=`loom.rejected` · JSON snapshot 또는 live `loom`(`--loom-dsn`, ER 보류만 — 결정 기록 후 다음 적재가 반영) (`python -m pipeline.review_cli`) |
| `argo` | Stage1 K8s 오케스트레이션: controller Helm values(`server.enabled=false`·UI off) + Hydra/Puppy `WorkflowTemplate`/`CronWorkflow` (`run_id`·스텝 `retryStrategy`). 매니페스트 SoR=`deploy/k8s/argo/` |
| `batch` | M4 파일럿 테넌트 Hydra **배치 1회**: compiler(pilot YAML + catalog) → pre-ER → embed/index → ER classify → `BatchObservation` 카운트. Active MERGE 없음. `build_oneshot_workflow` + `loom-pipeline` SA. 관측 확인: `summarize_batch_observation` / `verify_observation_run_ids` |

통과분(`ok_entities` / `ok_relationships`)은 `index_entities_with_embeddings`로 파생 인덱스 write-intent를 만든 뒤 ER에서 소비한다. LLM 결과를 Active에 직행시키지 않는다. Puppy/`backend!=hydra`에는 벡터 인덱스 경로 없음.

### 수동 리뷰 CLI (`pipeline.review_cli`)

스냅샷 JSON(테스트·오프라인)으로 큐를 다룬다. ER 보류(`er_pending`)는 `--loom-dsn`(기본 env `LOOM_PG_DSN`)이면 live `loom`에서 조회·결정한다. live 결정은 **기록만** 하고 그래프는 다음 `hydra_load`가 반영한다(`loom.er_pending`에 전체 속성이 없으므로):

- promote → `loom.nodes` Pending → Active, `run_id = review:<--review-id>`(수동 결정 표지 — 이후 인덱스 동기화의 Active 행과 구분), `er_pending` 행 삭제
- reject → `loom.rejected`(이름·`id_keys`·충돌 상대 `matched_id`) 기록, `er_pending`·Pending `nodes` 행 삭제
- `hydra_load --loom-dsn`은 적재 전 결정(`loom_pg.fetch_er_decisions`)을 읽어, ER이 보류로 보낼 개체 중 수동 Active는 `confirm_manual`로 적재하고 거절은 건너뛴다(엣지도 버림). 충돌 없이 풀리는 개체에는 결정을 쓰지 않는다.
- `:PendingReview`(Hydra)는 `--hydra-url`(토큰 env `HYDRA_AUTH_TOKEN`)이면 live. 결정은 노드를 지우지 않고 `decision`(`promoted`|`rejected`)·`decided_by`(`review:<id>`)·`decided_at`을 표시한다 — 적재 MERGE는 자기 필드만 SET하므로 표시가 남아 다음 적재에 다시 큐에 오르지 않고(ARCHITECTURE §1.7 폐기 금지), `list`는 표시 없는 것만. promote는 `--entity` 보정 JSON을 `confirm_manual` → Active MERGE(컴파일 템플릿)로 즉시 쓰고, reject는 `loom.rejected`(`--loom-dsn` 필수, `fingerprint` 기록)에도 남긴다.

```bash
.venv/bin/python -m pipeline.review_cli list --snapshot @queue.json
.venv/bin/python -m pipeline.review_cli promote --snapshot @queue.json --storage er_pending --id 'Person:x'
.venv/bin/python -m pipeline.review_cli reject --snapshot @queue.json --storage pending_review --id '<fingerprint>' --reason manual_reject
.venv/bin/python -m pipeline.review_cli list --loom-dsn "$LOOM_PG_DSN" --store-id hydra
.venv/bin/python -m pipeline.review_cli promote --loom-dsn "$LOOM_PG_DSN" --store-id hydra --storage er_pending --id 'Organization:00365590' --review-id eric-1
.venv/bin/python -m pipeline.review_cli list --hydra-url http://localhost:8443 --store-id hydra
.venv/bin/python -m pipeline.review_cli reject --hydra-url http://localhost:8443 --loom-dsn "$LOOM_PG_DSN" --store-id hydra --storage pending_review --id '<fingerprint>' --review-id eric-1
```

- `list` — Hydra pending + ER pending을 한 큐로(storage 필드 유지)
- `promote` — ER는 속성으로 `confirm_manual`; `:PendingReview`는 `--entity` 보정 JSON 필수
- `reject` — `make_rejected` → `loom.rejected` + 원본 clear-intent (`DETACH DELETE` 또는 er_pending/nodes delete)

### 인덱스 동기화 · replay

- 모든 `loom.nodes` upsert row는 **`source_version` + `updated_at`** 를 갖는다 (`loom_index`).
- `IndexSyncCursor(store_id, source_version, updated_at)` 는 스토어별 **마지막 성공 적용** watermark.
- 비교 키: `(updated_at, source_version)` 사전식(ISO-8601 `updated_at` 우선).
- `plan_index_sync` / `apply_index_sync`: cursor 이하·또는 existing row meta가 incoming을 덮으면 skip.
- writer 중 실패 → 성공분까지만 cursor 전진; `replay_index_sync`가 잔여만 재적용 (ARCHITECTURE §5.5).

### 저장 위치 분리 (혼용 금지)

| reason | storage | write-intent |
|--------|---------|--------------|
| `unknown_type` / `unknown_relationship` / `validation_failure` | Hydra `:PendingReview` | `storage=pending_review` + Cypher MERGE |
| `identity_ambiguous` | Postgres `loom` | `storage=er_pending` + `loom.nodes`/`loom.er_pending` upsert |
| `low_similarity` (Rejected) | Postgres `loom.rejected` | `storage=rejected` + `loom.rejected` insert |

`make_pending(identity_ambiguous)` · `make_er_pending(validation_*)` 는 거부한다. 임베딩 밴드: high=`0.75` · low=`0.55` (`pipeline.er`).

### Argo Workflows (`pipeline.argo` · `deploy/k8s/argo`)

- Controller: Helm `argo/argo-workflows` + `values-controller.yaml` — **Server/UI 비활성** (`server.enabled=false`). 관측은 `kubectl` / `argo` CLI.
- Templates: `loom-puppy-stage1` (corp-master → fnltt-bulk → stake-filings → corp-profile → filings → documents → parse-filings). Hydra MERGE·PuppyGraph schema 배포·DS002 `reports` 스텝은 없다. OpenDART 스텝은 직렬이고 corp-profile은 `--workers 1` — 동시 호출이 몰리면 OpenDART가 egress IP를 끊는다(2026-12-23). OpenDART HTTP(`UrllibJsonGetter`·`FnlttSession`)는 끊김·타임아웃·5xx·429를 5·10·20·40s backoff로 재시도한다.
- Puppy DAG는 `opendart.pg`(`--corp-master`·`--corp-profile`)·`opendart.stake`·`opendart.fnltt`·`opendart.filings`·`opendart.filing_docs`(`--download`/`--parse`)를 `--apply`로 실행한다. Open DART 키는 Secret `loom-opendart` / `crtfc_key` → env `DART_CRTFC_KEY`. PG 비밀번호는 Secret `puppy-postgres`/`POSTGRES_PASSWORD` → `PUPPY_PG_PASSWORD`.
- Cron: Puppy `0 2 * * *` UTC → template ref; `run_id={{workflow.name}}`. Hydra Cron/Template은 배포하지 않는다.
- 파라미터: `run_id`·`tenant_id`·**`store_id`**·`ontology_version`(테넌트 `ontology.yaml` SSOT 동적 반영, `dart`=`0.4.1`)·`source_version`·`backend`. catalog/sources 기본 경로 = `tenants/<tenant_id>/stores/<store_id>/` (`pipeline.paths.tenant_store_path`). Hydra 기본 `store_id=hydra`, Puppy 기본 `store_id=puppy`.
- Hydra 기본 store `hydra` (테넌트 `dart`) (`tenants/dart/stores/hydra/catalog.yaml`). Puppy 기본 store `puppy` (테넌트 `dart`). M4 파일럿 배치는 `tenants/demo/stores/hydra/catalog.yaml`.
- SA: `loom-pipeline` (`serviceaccount-pipeline.yaml`). Oneshot: `pipeline.batch.build_oneshot_workflow`.
- 이미지: 전 스텝 `PIPELINE_IMAGE` = `ghcr.io/didim-app-team/loom-pipeline:main`. `pipeline/Dockerfile`(빌드 컨텍스트 = 루트; `compiler`·`pipeline`·`mcp` 설치 + `tenants/` 동봉, `WORKDIR /app` — CLI가 `tenants/…` 상대경로를 읽음). `main` push 시 `.github/workflows/pipeline-image.yml`이 `:main`·`:sha-<sha>` 푸시 (`linux/amd64`·`linux/arm64` 멀티 아키텍처).
- 설치: `bash deploy/k8s/argo/install-controller.sh` 후 `kubectl apply -k deploy/k8s/argo`.
- Active 수동 승격은 Cron에 넣지 않음 (`review_cli`).

### 파일럿 배치 1회 (`pipeline.batch`)

```python
from pipeline.batch import run_pilot_batch_once
obs = run_pilot_batch_once(
    docs, ontology_path="tenants/demo/ontology.yaml", catalog_path="tenants/demo/stores/hydra/catalog.yaml",
    embedder=embedder, llm=llm, run_id="…",
)
# obs.meta.run_id · ok_* · schema_pending · er_pending · rejected · unmatched · active_merge
```

### 관측 카운트 확인 (`summarize_batch_observation`)

```python
from pipeline.batch import run_pilot_batch_once, summarize_batch_observation, verify_observation_run_ids
obs = run_pilot_batch_once(docs, …, run_id="…")
summary = summarize_batch_observation(obs)
# summary["run_id"] · schema_pending_by_reason · er_pending_count · active_merge_count · …
verify_observation_run_ids(obs)  # pending/rejected/index run_id stamp
```

## Commands

```bash
# 루트 .venv (모노레포)
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest pipeline/tests
# 또는 전체
.venv/bin/pytest
# 수동 리뷰 CLI
.venv/bin/python -m pipeline.review_cli list --snapshot @queue.json
# Stage1 이미지 로컬 빌드 (CI는 main push 시 GHCR 푸시)
docker build -f pipeline/Dockerfile -t loom-pipeline:local .
# Argo controller + templates (클러스터)
bash deploy/k8s/argo/install-controller.sh
kubectl apply -k deploy/k8s/argo   # includes loom-pipeline SA + loom-stage1-work PVC
# Open DART 키 (클러스터; 값은 저장소에 두지 않음)
# kubectl -n loom create secret generic loom-opendart --from-literal=crtfc_key="$DART_CRTFC_KEY"
# 로컬 fetch (sources 기본 = tenants/dart/stores/hydra/sources.yaml)
.venv/bin/python -m pipeline.fetch_source --tenant-id dart --out-dir data/opendart
# Hydra 적재 (ingest.jsonl → ER → Active MERGE; port-forward 8443 후, --dry-run은 쓰지 않음)
HYDRA_AUTH_TOKEN=... .venv/bin/python -m pipeline.hydra_load --ingest data/opendart/ingest.jsonl --out-dir data/opendart --tenant-id dart --store-id hydra --ontology-version 0.4.1 --hydra-url http://localhost:8443 [--dry-run] [--llm-model qwen4:35b-a3b-nvfp4]
# Hydra Active 노드 → Postgres loom.nodes 파생 인덱스(halfvec 768) 동기화
HYDRA_AUTH_TOKEN=... LOOM_PG_DSN=... .venv/bin/python -m pipeline.loom_index --sync-hydra --tenant-id dart --store-id hydra --ontology-version 0.4.1 --hydra-url http://localhost:8443 --embed-host http://localhost:11434
# ER 보류(loom.er_pending) 모델 보조 판정·근거 부착 (자동 승격 없음)
HYDRA_AUTH_TOKEN=... LOOM_PG_DSN=... .venv/bin/python -m pipeline.er_assist --loom-dsn "$LOOM_PG_DSN" --hydra-url http://localhost:8443 --model qwen4:35b-a3b-nvfp4
# H3 LLM 과업 물질화 (과업 행 → 엔티티·관계·_review 행, org_identity 전에)
.venv/bin/python -m pipeline.llm_extract --ingest data/opendart/hydra/h3/tasks.jsonl --out data/opendart/hydra/h3/ingest.jsonl --model qwen4:35b-a3b-nvfp4
# Organization 키 통일 (ingest.jsonl → corp_code 치환본, hydra_load 전에)
.venv/bin/python -m pipeline.opendart.org_identity --ingest data/opendart/ingest.jsonl --company-dir data/opendart/raw/company --out data/opendart/ingest.canon.jsonl
# Puppy DART 정형 적재 (fixture)
.venv/bin/python -m pipeline.opendart.pg --from-fixtures pipeline/tests/fixtures/opendart --apply-kubectl
# Puppy DART 기업마스터 (corpCode ZIP, 스케줄 없음; sources 기본 = stores/puppy)
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart --corp-master --apply-kubectl
# Puppy DART 기업개황 (company.json, 하루 상한·여러 날)
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart --corp-profile --apply-kubectl
# Puppy DART 재무제표 일괄 (fnltt ZIP, 스케줄 없음, 키 불필요)
.venv/bin/python -m pipeline.opendart.fnltt --years 2015-2026 --apply-kubectl
# 재무 행 id(line_id) 채움 + 집계 materialized view 생성/갱신 (다운로드 없음)
.venv/bin/python -m pipeline.opendart.fnltt --views-only --apply-kubectl
# Puppy DART 지분공시 (majorstock·elestock, 하루 상한·여러 날)
.venv/bin/python -m pipeline.opendart.stake --apply-kubectl
# 공시 목록 list.json → dart.filings
.venv/bin/python -m pipeline.opendart.filings --apply-kubectl
# 공시 ZIP 수신
.venv/bin/python -m pipeline.opendart.filing_docs --download --apply-kubectl
# 공시 ZIP 파싱 → dart.filing_document · filing_section · filing_table · filing_cell
.venv/bin/python -m pipeline.opendart.filing_docs --parse --apply-kubectl
```
