# compiler — DESIGN

테넌트 ontology YAML + store catalogs → 산출물. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §4.  
논리 스키마: [tenants/DESIGN.md](../tenants/DESIGN.md).

## 상태

| 시점 | 내용 |
|------|------|
| **M5** | 입력·산출물 **계약만** 이 문서에 고정. 런타임 일부는 아직 단일 catalog 경로 As-Is일 수 있음 |
| **M6** | 새 레이아웃 로드·`store_id`·버전 핀 검증·테넌트 MCP descriptors 구현 |
| **M6 (입력)** | `compiler.load.load_tenant` — `tenants/<id>/ontology.yaml` + `stores/*/catalog.yaml` 일괄 로드 (`TenantInputs`) |
| **M6 (버전 핀)** | `load_tenant`: store `ontology_version` ≠ ontology SSOT → `ValueError` (부분 로드 없음) |
| **M6 (산출물)** | `compile_tenant` / `artifact_root(store_id)` · tenant mcp descriptors; Cypher MERGE `$store_id` |
| **M6 (store_id Cypher)** | hydra MERGE/PendingReview 템플릿 `$store_id` (구 `$tenant_id` 바인딩 제거) |
| **M6 (extract hosts)** | hydra `extract_schema`/`hydra_load_templates` = store `hosts`; 출력 키 정렬 |
| **M6 (hosts)** | `validate_store_hosts` (⊆ 온톨로지·엔드포인트·Puppy mappings) · `validate_hosts_coverage` (전 타입 ≥1 스토어) — `compile_*` 진입 |
| **M6 (golden)** | `compiler/tests/goldens` — demo/dart `compile_tenant` + 복합 `id_keys` `compile_artifacts` (`test_compile_goldens`) |

## 역할

온톨로지(논리)와 스토어(백엔드·매핑·`hosts`)를 **한 번만** 해석한다. 잡·쿼리 실행은 하지 않는다.

## 입력 (To-Be, M6)

| 입력 | 필수 | 용도 |
|------|------|------|
| `tenants/<tenant_id>/ontology.yaml` | yes | 타입·관계·hints·`id_keys` · **`ontology_version` SSOT** |
| `tenants/<tenant_id>/stores/<store_id>/catalog.yaml` | yes (스토어마다) | `store_id`, `backend`, `ontology_version` 핀, `hosts`, puppy 시 `sources`/`mappings` |
| 시크릿 값 | no | Pipeline 배포 시 주입; compile 시 `secret_ref`만 |

검증 (하나라도 실패하면 **compile 실패**, 부분 발행 없음):
- 온톨로지 불변 규칙·이름 정규식·예약어 ([tenants/DESIGN.md](../tenants/DESIGN.md)).
- 각 store `backend` ∈ `{hydra, puppy}` (스토어당 하나만).
- store `ontology_version` == ontology SSOT (문자열 완전 일치).
- 선택 `tenant_id` 메타가 있으면 디렉터리 id와 일치.
- **`hosts`:**
  - `hosts.entities` / `hosts.relationships` ⊆ 온톨로지 타입.
  - 관계를 호스팅하는 스토어는 그 관계의 `from`/`to` entity도 호스팅.
  - 온톨로지 모든 entity·relationship은 최소 1개 스토어에 호스팅 (런타임 `coverage_miss` 사전 차단).
- Hydra `mappings.documents`: `emit` 항목은 `entity`·`relationship` 중 하나, 타입 ⊆ `hosts`, `set` 키 ⊆ 속성(엔티티는 `id_keys` 포함), 관계 `from`/`to`는 앞선 `as`이고 끝점 타입 일치, `${…}`는 `doc.*`(고정 필드)·`val.<CODE>`·`text.<CODE>`만, 행 항목(`each`)은 문서 항목만 참조 가능 (`validate_document_mappings`).
- Puppy: 호스팅한 타입마다 mappings 존재; mappings 논리 키 = 온톨로지 속성명; `id_keys` ⊆ fields keys; 관계 `from_fields`/`to_fields` ⊇ 양 끝 `id_keys`.

## 산출물 (To-Be)

스토어별 공통 루트: `ontology_version`, `store_id`(필수), `backend` (선택 메타 `tenant_id`). 출력은 타입·키 이름순 정렬로 **결정적**(golden diff 안정).

### 1. `extract_schema` (hydra 스토어)

`store_id`·`backend: hydra`·entities/relationships/`pending_review_policy` (`identity_ambiguous`→`er_pending`).  
범위 = **해당 스토어 `hosts`** 의 타입만 (테넌트에 Hydra 스토어가 여럿이면 스토어마다 다름).

### 2. `hydra_load_templates` (hydra 스토어)

임의 `id_keys`(복합 포함)와 **`store_id`** 바인딩.

```text
UNWIND $rows AS row
MERGE (n:Person {store_id: $store_id, ext_id: row.keys.ext_id})
SET n += row.keys, n += row.properties, n.store_id = $store_id
```

`row.keys`(온톨로지 `id_keys`)와 `row.properties`(적재 props)를 **그래프 속성**으로 기록한다. MCP exact/bind 전제.

`PendingReview`: `MERGE (p:PendingReview {fingerprint, store_id})`.

### 2b. `document_mappings` (hydra 스토어, 선택)

`catalog.mappings.documents`를 검증한 뒤 서식 코드 순으로 정렬해 `{ontology_version, store_id, backend, documents: {<ACODE>: {title, emit[]}}}`로 낸다. 없으면 산출물을 만들지 않는다. 모양: [ARCHITECTURE.md](../ARCHITECTURE.md) §3.

### 3. `puppy_schema.json` (puppy 스토어)

catalog mappings → `node[]` / `edge[]`; sources → `catalog[]`.  
**이름 정규화 계약:** node/edge `label` = 온톨로지 타입명, `id`/`attribute` 이름 = 온톨로지 속성명 (물리 컬럼은 `mappedField`에만). 따라서 MCP는 Hydra·Puppy에 같은 라벨·속성 Cypher를 보내고, Hydra에만 `store_id`를 추가한다.

**엣지 id:** 엣지 `id` = `fromKey` + `toKey` 열(공유 열은 한 번만), `mappedField`·`attribute`에도 포함한다. 계약상 엣지는 `(타입, from 키, to 키)`가 유일하므로 별도 열 없이 id가 된다. id가 없으면 PuppyGraph가 같은 타입 엣지를 구별하려고 모든 열을 읽고 해시해 느려진다(업로드 경고).

**타입 매핑:** 온톨로지 `string` → `STRING`, `float` → `DOUBLE`, `bool` → `BOOLEAN`. 원천 열 타입이 PuppyGraph 타입과 맞아야 업로드가 통과한다 — 금액은 `double precision`(정밀도 없는 `numeric`은 `String`으로 읽힘), 날짜 열은 `text`로 낸다. `int`는 puppy 호스팅 속성에 쓰일 때 추가한다.

### 4. `mcp_tool_descriptors` (테넌트 단위)

```json
{
  "ontology_version": "0.1.0",
  "tenant_id": "dart",
  "stores": [
    { "store_id": "hydra", "backend": "hydra", "hosts": { "entities": ["Person", "Organization"], "relationships": ["WORKS_AT"] } },
    { "store_id": "puppy", "backend": "puppy", "hosts": { "entities": ["Person", "Organization"], "relationships": ["WORKS_AT"] } }
  ],
  "allowed_entity_types": ["Person", "Organization"],
  "allowed_relationship_types": ["WORKS_AT"],
  "entities": {
    "Person": { "id_keys": ["ext_id"], "properties": ["ext_id", "name"], "filterable": ["name"] },
    "Organization": { "id_keys": ["ext_id"], "properties": ["ext_id", "name"], "filterable": ["name"] }
  },
  "relationships": {
    "WORKS_AT": { "from": "Person", "to": "Organization", "properties": [], "default_direction": "out" }
  },
  "filter_operators": ["eq"],
  "tools": ["list_entity_types", "list_relationship_types", "search_entities", "run_cypher"]
}
```

허용 목록은 테넌트 온톨로지 기준. `entities`/`relationships`는 MCP 가드·bind join(`id_keys`)·경로 분할(endpoint)용 — MCP는 온톨로지 YAML을 직접 읽지 않는다. Puppy-only 타입이 descriptors에 들어가도 엔진은 `hosts`/mappings로 푸시다운 대상을 고른다(M8).

## 처리 흐름 (To-Be, M6)

1. ontology + 전 store catalog 로드·버전 핀·참조 무결성 검증
2. 스토어별: hydra → extract + hydra templates; puppy → puppy_schema
3. 테넌트 단위 mcp_tool_descriptors 발행
4. 실패 시 부분 발행 금지

## 로드 API (M6 입력)

| 함수 | 역할 |
|------|------|
| `load_ontology(path)` | 단일 ontology YAML |
| `load_catalog(path)` | 단일 store `catalog.yaml` |
| `load_tenant(tenant_dir)` | `ontology.yaml` + `stores/*/catalog.yaml` → `TenantInputs` |

`load_tenant` 검증: `ontology.yaml`·`stores/<store_id>/catalog.yaml` 존재, catalog `store_id` == 디렉터리명, 선택 `tenant_id` 메타 == `tenants/<id>`, **store `ontology_version` == ontology SSOT**(문자열 완전 일치).

## Compile API

| 함수 | 역할 |
|------|------|
| `compile_artifacts(ontology, catalog)` | **단일 스토어** 산출물 + 그 스토어만 담은 테넌트 MCP envelope (`stores` 길이 1) |
| `compile_tenant(TenantInputs)` | 전 스토어 산출물(`stores.<id>.*`) + 테넌트 MCP (`stores[]`·`hosts` 필수) |

| 영역 | 현재 | 후속 M6 |
|------|------|---------|
| `artifact_root` | `store_id` 필수 · `backend` · 선택 `tenant_id` | — |
| MCP descriptors | `stores[]`+`hosts` + `entities`/`relationships` detail | — |
| 온톨로지 검증 | `validate_ontology` (정규식·예약어·id_keys·filterable⊆) — `compile_*` 진입 | — |
| Cypher MERGE 스코프 | `$store_id` (artifact meta `tenant_id` 선택) | — |
| `hosts` 검증 | `validate_store_hosts` + `validate_hosts_coverage` — `compile_*` 진입 | — |
| extract 범위 | 스토어 `hosts`만 · 타입/속성 키 정렬(결정적) | — |
| golden | `tests/goldens/*.json` ↔ `compile_tenant` / 복합 id_keys | — |

## Commands

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
pytest compiler/tests
# golden drift → regenerate compiler/tests/goldens/*.json then re-run
```
