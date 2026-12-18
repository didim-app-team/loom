# compiler — DESIGN

테넌트 ontology YAML + store catalogs → 산출물. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §4.  
논리 스키마: [ontology/DESIGN.md](../ontology/DESIGN.md).

## 상태

| 시점 | 내용 |
|------|------|
| **M5** | 입력·산출물 **계약만** 이 문서에 고정. 런타임은 구 `ontology/*.yaml` + `tenants/<id>/catalog.yaml` As-Is |
| **M6** | 새 레이아웃 로드·`store_id`·버전 핀 검증·테넌트 MCP descriptors 구현 |

## 역할

온톨로지(논리)와 스토어(백엔드·매핑·`hosts`)를 **한 번만** 해석한다. 잡·쿼리 실행은 하지 않는다.

## 입력 (To-Be, M6)

| 입력 | 필수 | 용도 |
|------|------|------|
| `tenants/<tenant_id>/ontology.yaml` | yes | 타입·관계·hints·`id_keys` · **`ontology_version` SSOT** |
| `tenants/<tenant_id>/stores/<store_id>/catalog.yaml` | yes (스토어마다) | `store_id`, `backend`, `ontology_version` 핀, `hosts`, puppy 시 `sources`/`mappings` |
| 시크릿 값 | no | Pipeline 배포 시 주입; compile 시 `secret_ref`만 |

검증:
- 각 store `backend` ∈ `{hydra, puppy}` (스토어당 하나만).
- store `ontology_version` == ontology SSOT (문자열 완전 일치). 아니면 **compile 실패**.
- 선택 `tenant_id` 메타가 있으면 디렉터리 id와 일치.
- Puppy: mappings 논리 키 = 온톨로지 속성명; `id_keys` ⊆ fields keys.

## 산출물 (To-Be)

스토어별 공통 루트: `ontology_version`, `store_id`, `backend` (선택 메타 `tenant_id`).

### 1. `extract_schema` (hydra 스토어)

`store_id`·`backend: hydra`·entities/relationships/`pending_review_policy` (`identity_ambiguous`→`er_pending`).

### 2. `hydra_load_templates` (hydra 스토어)

임의 `id_keys`(복합 포함)와 **`store_id`** 바인딩.

```text
UNWIND $rows AS row
MERGE (n:Person {store_id: $store_id, ext_id: row.keys.ext_id})
SET n += row.properties, n.store_id = $store_id
```

`PendingReview`: `MERGE (p:PendingReview {fingerprint, store_id})`.

### 3. `puppy_schema.json` (puppy 스토어)

catalog mappings → `node[]` / `edge[]`; sources → `catalog[]`.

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
  "filter_operators": ["eq"],
  "tools": ["list_entity_types", "list_relationship_types", "search_entities", "run_cypher"]
}
```

허용 목록은 테넌트 온톨로지 기준. Puppy-only 타입이 descriptors에 들어가도 엔진은 `hosts`/mappings로 푸시다운 대상을 고른다(M8).

## 처리 흐름 (To-Be, M6)

1. ontology + 전 store catalog 로드·버전 핀·참조 무결성 검증
2. 스토어별: hydra → extract + hydra templates; puppy → puppy_schema
3. 테넌트 단위 mcp_tool_descriptors 발행
4. 실패 시 부분 발행 금지

## As-Is API (M5~; M6에서 교체)

현행 `compiler.load` / `compile_artifacts` / `id_keys.merge_*` / `artifact_root`는 **`tenant_id` + 단일 catalog** 모델. Commands·pytest는 구 경로를 가리킬 수 있다.

| 영역 | As-Is | To-Be (M6) |
|------|-------|------------|
| 스코프 키 | `tenant_id` in MERGE | `store_id` |
| 입력 | `ontology/*.yaml` + `tenants/<id>/catalog.yaml` | `tenants/<id>/ontology.yaml` + `stores/*/catalog.yaml` |
| MCP descriptors | 단일 `backend` | `stores[]` + `hosts` |

## Commands

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
pytest                           # compiler/tests (As-Is until M6)
```
