# compiler — DESIGN

Canonical YAML + 테넌트 catalog → 산출물. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §4.  
논리 필드: [ontology/DESIGN.md](../ontology/DESIGN.md). 테넌트 필드: `tenants/<id>/catalog.yaml`.

## 역할

온톨로지(논리)와 테넌트(백엔드·매핑)를 **한 번만** 해석한다. 잡·쿼리 실행은 하지 않는다.

## 입력

| 입력 | 필수 | 용도 |
|------|------|------|
| Canonical Ontology YAML | yes | 타입·관계·hints·`id_keys` |
| `tenants/<id>/catalog.yaml` | yes | `backend`, `ontology_version` 핀, puppy 시 `sources`/`mappings` |
| 시크릿 값 | no | Pipeline 배포 시 주입; compile 시 `secret_ref`만 |

`backend`가 `hydra` \| `puppy`가 아니거나 둘 다이면 실패한다.

## 산출물

공통 루트 필드: `ontology_version`, `tenant_id`, `backend`.

### 1. `extract_schema` (`backend: hydra`만)

```json
{
  "ontology_version": "0.1.0",
  "tenant_id": "demo",
  "backend": "hydra",
  "entities": {
    "Person": {
      "id_keys": ["ext_id"],
      "required_properties": ["ext_id"],
      "properties": { "ext_id": "string", "name": "string" },
      "extract_hints": {}
    }
  },
  "relationships": {
    "WORKS_AT": {
      "from": "Person",
      "to": "Organization",
      "properties": {},
      "extract_hints": {}
    }
  },
  "pending_review_policy": {
    "unknown_type": "pending_review",
    "unknown_relationship": "pending_review",
    "validation_failure": "pending_review",
    "identity_ambiguous": "er_pending",
    "discard": false
  }
}
```

`identity_ambiguous` → `er_pending`은 Hydra `:PendingReview`가 아니라 Pipeline ER Pending(Postgres `loom`) 경로다 — [ARCHITECTURE.md](../ARCHITECTURE.md) §5.4 · [pipeline/DESIGN.md](../pipeline/DESIGN.md).

### 2. `hydra_load_templates` (`backend: hydra`만)

임의 `id_keys`(복합 키 포함)와 `tenant_id`를 바인딩한다.

규칙:
- 노드 MERGE 키 = `tenant_id` + 모든 `id_keys` (이름 그대로 `row.keys.<name>`).
- 관계: from/to 각각의 `id_keys`를 `row.from_keys` / `row.to_keys`로 바인딩 후 `MERGE` 엣지. `tenant_id`로 MATCH 범위를 제한.
- `PendingReview`: `MERGE (p:PendingReview {fingerprint, tenant_id})`.

예시(단일 키 Person — 생성기는 키 목록을 순회해 일반화):

```text
UNWIND $rows AS row
MERGE (n:Person {tenant_id: $tenant_id, ext_id: row.keys.ext_id})
SET n += row.properties, n.tenant_id = $tenant_id
```

복합 키 예: `id_keys: [org_code, code]` → MERGE 속성에 `org_code`, `code` 모두 포함.

### 3. `puppy_schema.json` (`backend: puppy`만)

- catalog `mappings.entities` / `mappings.relationships` → `node[]` / `edge[]` + `mappedField[]`
- `sources` → `catalog[]` (`secret_ref`는 배포 시 주입; JDBC는 Pipeline이 채움)
- 매핑 없는 타입은 schema에 넣지 않음
- Canonical의 `id_keys`·property 이름과 `fields` 타깃이 일치해야 함 (`id_keys` ⊆ `fields` keys ⊆ entity properties)
- relationship 매핑: `from_fields` / `to_fields`(엔드포인트 `id_keys` → 원천 컬럼) + 선택 `fields`(엣지 props). from/to entity는 둘 다 `mappings.entities`에 있어야 함
- 속성 타입: 파일럿 `string` → Puppy `STRING` (`date`/`datetime`/`string[]`는 ROADMAP Defer)

### 4. `mcp_tool_descriptors` (항상)

```json
{
  "ontology_version": "0.1.0",
  "tenant_id": "demo",
  "backend": "hydra",
  "allowed_entity_types": ["Person", "Organization"],
  "allowed_relationship_types": ["WORKS_AT"],
  "filter_operators": ["eq"],
  "tools": [ "... ARCHITECTURE §6.2 ..." ]
}
```

- `backend`는 테넌트 단일 값. per-type `routing` / `both` 없음.
- `backend: puppy`이면 `allowed_entity_types` / `allowed_relationship_types`는 **catalog `mappings`에 있는 타입만** 넣는다 (Canonical 전체 타입이 아님). 매핑 없는 라벨을 MCP 가드가 통과시킨 뒤 Puppy에서 조회 실패하는 일을 막는다.
- `backend: hydra`이면 Canonical의 전체 entity/relationship 이름을 허용 목록에 넣는다.
- 도구 목록: `list_*` · 통합 `search_entities` · `run_cypher`만 (ARCHITECTURE §6.2). neighbors/traverse/subgraph·`search_nodes`는 에이전트 도구로 노출하지 않음.
- `search_entities.filters`: exact (`eq`)만 enum/문서화; `query`는 `loom` 경로(Hydra).
- 무가드 raw Cypher / Cypher 쓰기 도구 없음.

## 처리 흐름

1. ontology + catalog 로드·검증 (`backend` 단일, 참조 무결성, puppy면 mappings 필수 항목)
2. `backend: hydra` → `extract_schema` + `hydra_load_templates` + `mcp_tool_descriptors`
3. `backend: puppy` → `puppy_schema.json` + `mcp_tool_descriptors` (extract/hydra 템플릿 미생성)
4. 실패 시 부분 발행 금지

## 향후 확장 (Defer): Action 컴파일

M0~M4 범위 밖. Action 레이어 도입 시 `mcp_tool_descriptors`에 `actions` 섹션을 추가한다.

- `ontology`의 `entities[].actions`와 `tenants/<id>/catalog.yaml`의 `actions` 바인딩(엔드포인트·메서드·`secret_ref`)을 교차 검증한다.
- **테넌트 catalog에 바인딩된 액션만** `mcp_tool_descriptors`에 발행한다(미바인딩 액션은 비활성).
- `backend: puppy`이면 `mappings`에 포함된 entity의 액션만 허용한다.

## id_keys 바인딩 API

`compiler.id_keys` — 키 목록을 순회해 MERGE map / 노드·관계 템플릿을 만든다.

| 함수 | 역할 |
|------|------|
| `merge_map_props(id_keys, keys_path=…)` | `tenant_id` + `keys_path.<name>` map fragment |
| `node_merge_template(label, id_keys)` | `UNWIND` + `MERGE` 노드 + `SET n.tenant_id` |
| `relationship_merge_template(…)` | from/to `id_keys` MATCH 후 엣지 `MERGE` + `SET r.tenant_id` |
| `pending_review_merge_template()` | `:PendingReview` MERGE on `fingerprint` + `tenant_id` |

빈 `id_keys`는 `ValueError`.

## tenant_id 산출물 API

`compiler.artifacts` — 모든 §4 산출물 루트에 `tenant_id`를 강제하고, hydra 템플릿·descriptors에 반영한다.

| 함수 | 역할 |
|------|------|
| `artifact_root(ontology_version, tenant_id, backend)` | 공통 루트; 빈 `tenant_id` → `ValueError` |
| `pending_review_policy()` | `extract_schema.pending_review_policy` — `identity_ambiguous`→`er_pending`, 스키마/`validation`→`pending_review`, `discard: false` |
| `extract_schema(…)` | hydra 전용 — entities/relationships/`pending_review_policy` 조립 |
| `hydra_load_templates(…)` | `backend: hydra` 고정 + entities/relationships/pending_review Cypher (`$tenant_id` 바인딩) |
| `puppy_schema(…)` | puppy 전용 — `catalog[]`/`node[]`/`edge[]` (+ `mappedField[]`); secret JDBC 미포함 |
| `mcp_tool_descriptors(…)` | 루트 `tenant_id` + 허용 타입·`filter_operators`·도구 이름 목록 |

## compile API

`compiler.load` · `compiler.compile` — ontology+catalog → §4 산출물 일괄 발행.

| 함수 | 역할 |
|------|------|
| `load_ontology(path)` / `load_catalog(path)` | YAML mapping 로드 (`PyYAML`) |
| `compile_artifacts(ontology, catalog)` | `backend: hydra` → extract+hydra templates+mcp; `backend: puppy` → puppy_schema+mcp (extract/hydra 미생성). 버전 핀·관계 from/to·puppy 매핑 무결성 검증. 도구 JSON Schema 상세는 후속. |

## Commands

루트 `.venv` (Python ≥3.12). `ensurepip` 없는 호스트는 `uv venv`로 생성.

```bash
# from repo root
uv venv .venv                    # or: python3 -m venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"       # or: pip install -e ".[dev]"
pytest                           # compiler/tests
```
