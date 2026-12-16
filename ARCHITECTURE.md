# ARCHITECTURE.md

loom의 컴포넌트 *간* 불변 계약과 인터페이스 형태. 컴포넌트 *내부*는 각 `DESIGN.md`를 본다.

## 1. 계약사항

1. **온톨로지가 중심이다.** 적재(Stage1)와 에이전트 사용(Stage2)은 동일 Canonical Ontology에 정렬된다.
2. **Canonical Ontology의 정본은 git의 `ontology/*.yaml`이다.** 논리 모델만 담는다(`name`, `id_keys`, `properties`, `extract_hints`, `search_hints`). HydraDB·PuppyGraph·DB·UI는 정본이 아니다. 관리 UI/API를 두더라도 export/sync 대상은 이 YAML이어야 한다.
3. **테넌트 배치는 `tenants/<id>/`에만 둔다.** 백엔드 모드(`hydra` \| `puppy`), 원천 연결, Puppy `source_mapping`, 시크릿 참조를 포함한다. Canonical YAML에 `source_mapping`·`backend`를 넣지 않는다.
4. **테넌트당 백엔드는 하나만 고른다 (Hydra-only 또는 Puppy-only).** `both`, Hydra↔Puppy 교차 다홉, Entity Linking/Stub 노드는 초기 범위(M0~M4)에서 제외한다.
5. **Stage1 적재 구현체는 Pipeline이다.** Hydra-only면 온톨로지 정렬 추출·적재. Puppy-only면 추출 없이 `puppy_schema`/catalog 배포만.
6. **Stage2 사용 구현체는 MCP이다.** 에이전트는 **온톨로지-가드된 Cypher**(허용 라벨·관계·`tenant_id`·읽기 전용 등)와 **통합 `search_entities`**로 질의한다. 검색은 MCP가 내부에서 라우팅하며 에이전트에게 저장소를 나누지 않는다: Hydra는 Postgres `loom`(의미/이름)과 그래프 exact, **Puppy는 `loom` 경로 없이 exact/그래프만**. 무가드 raw Cypher는 노출하지 않는다. **MCP 인스턴스 1개 = 테넌트 1개 + `ontology_version` 1개.**
7. **`pending_review`는 폐기하지 않는다.** `reason`으로 원인을 구분한다: 스키마 미정의(`unknown_type` / `unknown_relationship`), 검증 실패(`validation_failure`), 엔티티 해석 모호(`identity_ambiguous`). 재처리 경로는 reason별로 다르다(§5.4).
8. **정형 데이터를 HydraDB에 이중 복사하지 않는다.** Puppy-only 테넌트는 원천 DB에 데이터를 두고 PuppyGraph로만 조회한다.
9. **백엔드 제품은 self-host HydraDB와 self-host PuppyGraph다.** 테넌트가 모드를 고르고, Puppy 모드일 때 고객사별 적합 원천 DB를 catalog로 연결한다.
10. **`compiler/`만 Canonical YAML + 테넌트 catalog를 해석해 산출물을 만든다.** Pipeline·MCP는 컴파일 산출물만 소비한다.
11. **Hydra 격리는 `tenant_id` 속성으로 한다.** 본그래프·`PendingReview`의 모든 노드/관계에 `tenant_id`를 넣고, MERGE/조회 템플릿에 포함한다. 스키마/`validation` pending은 동일 그래프 내 `:PendingReview` 라벨로 본그래프와 분리한다.
12. **엔티티 해석(ER)·벡터 인덱스는 Hydra-only다.** Active 노드/엣지의 정본은 HydraDB다. PostgreSQL은 식별·후보 추론용 **파생 인덱스**(및 Rejected 보관)이며 두 번째 쓰기 원천이 아니다. PuppyGraph는 네이티브 벡터 검색이 없고, Puppy Stage1에 ER/임베딩 파이프라인을 두지 않는다.
13. **Hydra 보조 PostgreSQL은 aura NS 인스턴스를 우선 사용한다.** `aura` 네임스페이스에 PG(예: CNPG `aura-pg` / pooler)가 있으면 그에 연결하고, 없으면 **aura와 동일 major 버전·동일 계열(CNPG)** 로 설치한다. loom 객체는 공용 인스턴스 안 **`loom` 스키마**에만 둔다(aura 앱 스키마와 분리).

```mermaid
flowchart LR
  Ont["ontology_yaml_logical"]
  Ten["tenants_catalog_mapping"]
  Comp[compiler]
  Ont --> Comp
  Ten --> Comp
  Comp --> Pipe[Pipeline]
  Comp --> Mcp[MCP]
  Pipe -->|hydra_mode| Hydra[HydraDB]
  Comp -->|puppy_mode_schema| Puppy[PuppyGraph]
  Mcp -->|tenant_backend| Hydra
  Mcp -->|tenant_backend| Puppy
```

## 2. 컴포넌트와 경계

| 컴포넌트 | 책임 | 비책임 |
|----------|------|--------|
| `ontology/` | Canonical 논리 YAML 정본·버전 | 테넌트 매핑·런타임 |
| `tenants/` | 백엔드 모드·catalog·source_mapping·버전 핀 | 논리 타입 정의 |
| `skills/` | 에이전트 skill (`ontology-authoring` · `tenant-provisioning`, 미설계). `.cursor/skills` → 여기 | 결정적 compile·잡 실행 |
| `compiler/` | ontology + tenant → 산출물 (Python) | 잡 실행·에이전트 I/O |
| `pipeline/` | Stage1 (모드별 경로; Hydra면 ER·임베딩 동기화 포함) (Python) | 에이전트 검색 |
| `mcp/` | Stage2 가드 도구 (단일 백엔드) (Python) | 문서 추출·배치 적재 |
| HydraDB | Hydra-only Active 지식 그래프 정본 | 정형 원본 저장·네이티브 벡터 ANN(가정하지 않음) |
| PostgreSQL (Hydra 보조) | ER/검색·Rejected — aura NS PG 우선, 스키마 `loom` | Active 그래프 정본·aura 앱 스키마 |
| PuppyGraph | Puppy-only 테넌트 정형 그래프 조회 | 지식 쓰기 저장소·네이티브 벡터 검색 |

내부 설계: [ontology/DESIGN.md](ontology/DESIGN.md), [compiler/DESIGN.md](compiler/DESIGN.md), [pipeline/DESIGN.md](pipeline/DESIGN.md), [mcp/DESIGN.md](mcp/DESIGN.md).

## 3. Canonical Ontology 형태

정본은 `ontology/` 아래 YAML — **논리 스키마만**.

**파일럿 최소 세트 (확정 2026-12-15):** entities `Person`·`Organization`; relationship `WORKS_AT` (`Person`→`Organization`). Canonical 정본: [ontology/pilot.yaml](ontology/pilot.yaml) (`ontology_version: "0.1.0"`).

```yaml
ontology_version: "0.1.0"
entities:
  - name: Person
    id_keys: [ext_id]
    properties:
      - name: ext_id
        type: string
        required: true
      - name: name
        type: string
    extract_hints:
      aliases: [person, employee]
    search_hints:
      filterable: [name]
  - name: Organization
    id_keys: [ext_id]
    properties:
      - name: ext_id
        type: string
        required: true
      - name: name
        type: string
    extract_hints:
      aliases: [org, company]
    search_hints:
      filterable: [name]
relationships:
  - name: WORKS_AT
    from: Person
    to: Organization
    properties: []
    extract_hints:
      aliases: [works at, employed by]
    search_hints:
      default_direction: out
```

규칙:
- `entities[].name` / `relationships[].name`는 전역 유일.
- `relationships[].from` / `to`는 선언된 entity name여야 한다.
- `backend`, `source_mapping` 필드를 Canonical에 두지 않는다.

### 테넌트 catalog (`tenants/<id>/catalog.yaml`)

```yaml
tenant_id: demo
ontology_version: "0.1.0"
backend: hydra                 # hydra | puppy  (둘 중 하나만)
sources: []                    # puppy일 때 원천 연결
mappings:                      # puppy일 때 entity/relationship → 테이블
  entities: {}
  relationships: {}
```

Puppy 모드 예:

```yaml
tenant_id: demo
ontology_version: "0.1.0"
backend: puppy
sources:
  - name: primary
    type: postgresql
    secret_ref: tenants/demo/primary
mappings:
  entities:
    Organization:
      catalog: primary
      schema: public
      table: organizations
      fields:
        ext_id: id
        name: name
  relationships: {}
```

## 4. compiler 산출물 (컴포넌트 간)

입력: Canonical Ontology YAML + `tenants/<id>/catalog.yaml`.

| 산출물 | 언제 | 소비자 |
|--------|------|--------|
| `extract_schema` | `backend: hydra` | Pipeline 추출·분류 |
| `hydra_load_templates` | `backend: hydra` | Pipeline MERGE (`tenant_id`·임의 `id_keys` 바인딩) |
| `puppy_schema.json` | `backend: puppy` | Pipeline 배포 / PuppyGraph |
| `mcp_tool_descriptors` | 항상 | MCP (단일 `backend`, 허용 타입·도구) |

모든 산출물에 `ontology_version`, `tenant_id`, `backend`를 포함한다. 상세: [compiler/DESIGN.md](compiler/DESIGN.md).

## 5. Stage1 Pipeline 인터페이스

### 5.1 배치 메타

```json
{
  "run_id": "uuid",
  "tenant_id": "demo",
  "ontology_version": "0.1.0",
  "backend": "hydra",
  "source_version": "string",
  "started_at": "ISO-8601"
}
```

### 5.2 모드별 경로

| `backend` | Pipeline 동작 |
|-----------|----------------|
| `hydra` | ingest → extract → normalize → ER(임베딩·후보) → Active MERGE / ER Pending / Rejected / 스키마·검증 `pending_review` |
| `puppy` | `puppy_schema.json` + catalog 배포만 (추출·ER·Hydra 적재·임베딩 없음) |

### 5.3 추출 payload (Hydra 모드)

Extract 단계 산출(정규화 전). Pipeline만 소비한다. 적재·pending 기록 시 `tenant_id`를 모든 노드/관계(및 `:PendingReview`)에 부여한다.

```json
{
  "entities": [
    { "type": "Person", "properties": { "ext_id": "p-1", "name": "Ada" } }
  ],
  "relationships": [
    {
      "type": "WORKS_AT",
      "from_type": "Person",
      "from_keys": { "ext_id": "p-1" },
      "to_type": "Organization",
      "to_keys": { "ext_id": "o-1" },
      "properties": {}
    }
  ]
}
```

정규화 통과분에는 `tenant_id`·`source_id`가 붙고, 실패분은 §5.4 `reason`으로 `:PendingReview` write-intent가 된다. 상세: [pipeline/DESIGN.md](pipeline/DESIGN.md).

### 5.4 `pending_review` / ER 분류 (Hydra 모드)

| `reason` / 상태 | 조건 | 재처리·승격 |
|-----------------|------|-------------|
| `unknown_type` / `unknown_relationship` | 온톨로지에 없는 타입·관계 | Canonical YAML 확장 → 버전 bump → compiler → 재처리 잡. 격리: `:PendingReview` + `tenant_id` |
| `validation_failure` | 필수 키 누락·타입 불일치 등 | `extract_hints` 보강 후 재추출, 또는 수동 보정 후 재투입. 격리: `:PendingReview` + `tenant_id` |
| `identity_ambiguous` (ER Pending) | `id_keys` 불일치·이름/벡터 후보가 다른 Active를 가리킴(하드 충돌) 또는 벡터 유사도 중간 밴드 | **수동** Active 승격 또는 Rejected. Active 본그래프를 오염시키지 않음. **벡터만으로 Active 병합 금지** (`id_keys` 정확 매칭만 Active merge) |
| Rejected | 유사도가 낮은 밴드(또는 수동 거절) | `loom` 스키마 별도 테이블에 보관. 그래프 Active에 넣지 않음 |

스키마/`validation` pending과 ER Pending·Rejected는 폐기하지 않는다. Active 승격은 수동이다.
**저장 위치 혼용 금지:** 스키마/`validation`(`unknown_*` · `validation_failure`)는 Hydra `:PendingReview`만; `identity_ambiguous`(ER Pending)와 Rejected는 Postgres `loom`만(상세 DDL·write-intent: [pipeline/DESIGN.md](pipeline/DESIGN.md)).

### 5.5 적재·인덱스 경계

- **Hydra Active**: `MERGE`에 `tenant_id`와 `id_keys`(복합 키 포함). 관계도 `MERGE`. 일괄 배치 로드.
- **Hydra 파생 인덱스 (PostgreSQL)**: 배포는 §1.13(aura NS 우선 · 없으면 aura 동버전 설치 · 스키마 `loom`). DDL 초안(`loom.nodes` / `loom.rejected` / 선택 `loom.er_pending`)은 [pipeline/DESIGN.md](pipeline/DESIGN.md). 그래프 정본의 투영; 임베딩은 노드 텍스트 + **1홉 관계 텍스트**; 이웃 1홉 변경 시 재임베딩; `source_version` / `updated_at`으로 replay.
- **Puppy**: 원천 ETL·ER·벡터 인덱스 없음. schema/catalog 배포만.
- 재실행 idempotent.

상세: [pipeline/DESIGN.md](pipeline/DESIGN.md).

## 6. Stage2 MCP 인터페이스

### 6.1 배포 모델

**인스턴스 1개 = `tenant_id` 1 + `ontology_version` 1 + `backend` 1.**  
멀티 버전을 한 프로세스에서 맵으로 서빙하지 않는다(초기 범위).

### 6.2 도구 (최소 집합)

| Tool | 인자(요지) | 동작 |
|------|------------|------|
| `list_entity_types` | — | 로드된 온톨로지 entity 목록 |
| `list_relationship_types` | — | relationship 목록 |
| `search_entities` | `query?`, `type?`/`types[]?`, `filters?`(exact), limit | **하나의 검색 도구.** MCP가 내부 라우팅: `filters`(exact) 위주 → 그래프 백엔드; `query`/의미·이름 위주 → Postgres `loom`(Hydra, 기본 `Active`). 결과 형태 통일(시드 id·라벨·score?). Puppy는 `loom` 없으므로 exact/그래프 경로만 |
| `run_cypher` | `query`, params? | **온톨로지-가드 Cypher**(읽기 전용). 라벨·관계 ⊆ 허용 목록, Hydra면 `tenant_id` 강제. 쓰기·절차·가드 밖 심볼 거부. 이웃·다홉·서브그래프도 이 도구로 표현 |

패턴: **`search_entities` → 시드 → `run_cypher`**. 에이전트는 PG vs 그래프를 고르지 않는다. `get_neighbors` / `traverse` / `get_subgraph`는 초기 최소 집합에서 **제외**(후속 단축 도구로만 검토).

### 6.3 가드

1. type/predicate·Cypher 라벨/관계 ⊆ 허용 목록. 아니면 거부 + 허용 목록 힌트.
2. 그래프 조회는 인스턴스에 고정된 단일 백엔드만. Hydra면 `tenant_id` 조건 필수.
3. `run_cypher`는 읽기 전용; 무가드 raw / 쓰기 / 허용 밖 심볼 거부.
4. `search_entities`의 `loom` 경로는 Hydra만: `tenant_id`·허용 type·기본 `Active`. Puppy에서 `query`/loom 요청은 `error=loom_unavailable`(exact/`filters`만).
5. 설정 핀과 descriptors 버전 불일치는 기동 실패 또는 전 도구 `ontology_version_mismatch`(운영에서는 기동 시 검증 권장).

상세: [mcp/DESIGN.md](mcp/DESIGN.md).

## 7. 버전 일치

- 테넌트 catalog의 `ontology_version`이 Pipeline 배치·MCP 인스턴스 핀과 같아야 한다.
- bump: YAML 변경 → compiler(해당 테넌트 catalog 포함) → Pipeline/MCP 재배포.
- `unknown_*` pending만 온톨로지 bump 후 재처리. `validation_failure`·`identity_ambiguous`·Rejected는 §5.4 경로(수동 승격 포함).

## 8. 향후 확장 (Defer): Action 레이어

M0~M4 초기 범위 밖([ROADMAP.md](ROADMAP.md))이며, 도입 시 아래 경계를 따른다.

- **API 단일화:** 원천 DB 직접 쓰기를 두지 않고 도메인 API 호출로 통일해 `hydra`/`puppy` 백엔드와 무관하게 동작한다. 트랜잭션·권한·감사는 대상 API가 담당한다.
- **논리/물리 분리:** `ontology/`는 `entity` 타입에 논리 액션(이름·입력 스키마)만 선언하고, `tenants/<id>/catalog.yaml`이 테넌트별 엔드포인트·`secret_ref`를 바인딩한다.
- **컴파일/실행:** `compiler/`가 허용 `(entity_type, action)`만 `mcp_tool_descriptors`에 발행하고, `mcp/`는 읽기 전용 `run_cypher`와 분리된 가드 Action 도구로 실행한다.

상세 스케치: [ontology/DESIGN.md](ontology/DESIGN.md), [compiler/DESIGN.md](compiler/DESIGN.md), [mcp/DESIGN.md](mcp/DESIGN.md).

## 9. 관련 문서

- 일정: [ROADMAP.md](ROADMAP.md)
- 소개: [README.md](README.md)
- 워크플로: [AGENTS.md](AGENTS.md)
