# tenants — DESIGN

테넌트·스토어 배치 **내부** 설계. 컴포넌트 간 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §1·§3.

## 역할

- **`tenants/<tenant_id>/ontology.yaml`**: Canonical 논리 온톨로지 **SSOT** (`ontology_version` 정본).
- **`tenants/<tenant_id>/stores/<store_id>/`**: 백엔드·`hosts`·원천·mappings (논리 타입 정의 금지).

루트 `ontology/` 패키지는 **두지 않는다** (해체됨). 스키마 규칙은 이 문서 + ARCHITECTURE §3.

## 디렉터리

```
tenants/<tenant_id>/
  ontology.yaml
  stores/<store_id>/
    catalog.yaml
    sources.yaml          # 선택
    PLAN.md / DESIGN.md   # 선택 (도메인 계획)
skills/
  ontology-authoring/         # 초안
  store-catalog-authoring/    # 초안
```

파일럿: [dart/ontology.yaml](dart/ontology.yaml) · [demo/ontology.yaml](demo/ontology.yaml).  
dart 스토어: [dart/stores/hydra/](dart/stores/hydra/) · [dart/stores/puppy/](dart/stores/puppy/).

### 테넌트 skill

| Skill | 역할 |
|-------|------|
| `skills/ontology-authoring/` | 테넌트 `ontology.yaml` 작성·검증·제안 |
| `skills/store-catalog-authoring/` | store catalog·매핑·백엔드 배치 |

- 온톨로지 skill: 정본은 `tenants/<id>/ontology.yaml`. `backend` / `source_mapping` / `hosts` 금지.
- 스토어 skill(`store-catalog-authoring`): 논리 타입 정의 금지.
- 빈 SKILL stub 금지.

## ontology.yaml 스키마 (논리만)

### 루트

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `ontology_version` | string (semver) | yes | **SSOT.** store catalog·MCP/Pipeline 핀과 문자열 완전 일치 |
| `entities` | list | yes | |
| `relationships` | list | yes | |

### entity

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | yes | 테넌트 내 유일 (그래프 라벨) |
| `id_keys` | string[] | yes | 정규화·MERGE·**교차 스토어 조인** 키 (단일·복합) |
| `properties` | list | yes | |
| `properties[].type` | `string` \| `int` \| `float` \| `bool` | yes | `date`/`datetime`/`string[]` Defer |
| `properties[].required` | bool | no | `id_keys` 멤버는 **`required: true` 필수** |
| `extract_hints` | object | no | 추출 별칭 등 (Pipeline). `er_name_match: false` = 이름이 일반적인 타입(사건 등)이라 `hydra_load`의 이름 기반 ER 충돌 판정에서 제외. `er_distinct_by: [속성…]` = 이름이 같아도 이 속성이 양쪽에 있고 다르면 **다른 개체**(충돌 아님, 예: Person `birth_ym`·`sex`). `er_judge_hint: "<문장>"` = ER 모델 보조(`pipeline.er_assist`) 판정 프롬프트에 이 타입에만 덧붙이는 도메인 규칙. 관계의 `llm_hint: "<문장>"` = LLM 과업 추출(`pipeline.llm_extract`) 프롬프트에 덧붙이는 도메인 규칙, `llm_skip_names: [이름…]` = 그 과업에서 목적어로 쓰지 않고 버리는 지시어(예: `당사`) |
| `search_hints.filterable` | string[] | no | MCP `search_entities` filters 허용 속성 (`id_keys`는 항상 허용) |

**넣지 않음:** `backend`, `source_mapping`, `hosts` — store `catalog.yaml`.

### relationship

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | yes | 테넌트 내 유일 |
| `from` / `to` | string | yes | 선언된 entity `name` |
| `properties` | list | no | |
| `extract_hints` | object | no | |
| `search_hints.default_direction` | `out` \| `in` | no | 에이전트용 힌트만 (descriptors 노출). 가드·실행에 영향 없음 |

관계 식별: 관계에는 키가 없다. 한 스토어 안에서 **`(type, from id_keys, to id_keys)`당 엣지 1개** (MERGE 단위).

### 불변 규칙

- `id_keys` ⊆ `properties[].name`, 멤버는 `required: true`, 값은 비어 있지 않은 스칼라.
- `relationships[].from` / `to` ∈ `entities[].name`.
- `search_hints.filterable` ⊆ `properties[].name`.
- Canonical에 스토어·DB 특화 필드 금지.

### 이름 규칙 · 예약어

M8 Core IR 파서는 백틱 식별자를 지원하지 않는다.

| 대상 | 정규식 |
|------|--------|
| entity `name` | `^[A-Z][A-Za-z0-9_]*$` |
| relationship `name` | `^[A-Z][A-Z0-9_]*$` |
| property `name` | `^[a-z][a-z0-9_]*$` |

**예약 (금지):** property `store_id` · `tenant_id` · `bindings` (Hydra 격리 속성·MCP 예약 params와 충돌), entity `PendingReview`. 위반 시 compile 실패.

### 교차 조인 · `id_keys`

1. 매칭은 온톨로지 속성명 기준 `id_keys` 튜플 동등. 내부 element id로 조인하지 않는다.
2. 물리 컬럼명이 다르면 store `mappings`가 온톨로지 속성명으로 정규화한다.
3. 복합 키는 순서 포함 튜플 비교.
4. **키 네임스페이스:** 같은 테넌트·같은 entity type의 `id_keys` 값은 스토어가 달라도 같은 원천 식별자다. 스토어 간 ER는 없으며, 불일치는 MCP 조인 빈 매칭으로만 드러난다 (Stage1 보장: [pipeline/DESIGN.md](../pipeline/DESIGN.md) 「MCP 소비 계약」).

### 중복 `hosts`

동일 타입이 여러 스토어에 있으면 **양쪽 조회 후 `id_keys` 병합·중복 제거**. `hosts.priority` Defer — [mcp/DESIGN.md](../mcp/DESIGN.md).

## 버전

- SSOT = `tenants/<id>/ontology.yaml`의 `ontology_version`.
- store catalog 핀 ≠ SSOT → compiler 실패 · MCP 기동 거부 ([ARCHITECTURE.md](../ARCHITECTURE.md) §7).

## `pending_review`

`unknown_*` 승인 시에만 ontology YAML 확장·bump.  
`validation_failure`는 추출/보정 경로 — [pipeline/DESIGN.md](../pipeline/DESIGN.md).

## 향후 (Defer): `entity.actions`

논리 액션만 ontology에 선언. URL·`secret_ref`는 store/테넌트 바인딩.

## 파일럿 최소 세트 (`demo`)

`tenants/demo/ontology.yaml`과 ARCHITECTURE §3 예제가 이 세트다. `dart`는 0.2.0에서 확장했고(엔티티 6·관계 15, `WORKS_AT` → `OFFICER_OF`) 0.3.0에서 Organization 식별·분류 속성(`stock_code`·`jurir_no`·`bizr_no`·`induty_code`·`acc_mt`)을, 0.4.0에서 재무 집계(`BalanceSheet`·`IncomeStatement`·`CashFlow`)·상세(`…Line`) 6타입과 관계 6개를, 0.4.1에서 Person 소속 `corp_code`를 더했다 — [dart/ontology.yaml](dart/ontology.yaml).

| 종류 | name | 비고 |
|------|------|------|
| entity | `Person` | `id_keys=[ext_id]` |
| entity | `Organization` | 동일 |
| relationship | `WORKS_AT` | `Person`→`Organization` |

## Commands

```bash
python3 tenants/check_ontology_alignment.py
# ARCHITECTURE §3 예제 == tenants/demo/ontology.yaml · dart는 0.4.1(OFFICER_OF · Organization 식별 속성 · 재무 6타입) 규칙만 검사
```
