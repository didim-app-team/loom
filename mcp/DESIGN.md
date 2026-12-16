# mcp — DESIGN

Stage2 에이전트 사용 **내부** 설계. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §6.

## 역할

온톨로지-가드된 질의 표면을 제공한다. 에이전트 최소 집합은 **`list_*` + `search_entities`(통합 검색) + `run_cypher`(가드 Cypher)** 뿐이다. `loom` vs 그래프 exact는 **MCP 내부 라우팅**.

## 배포 모델

**인스턴스 1 = `tenant_id` 1 + `ontology_version` 1 + `backend` 1.**  
기동 시 `mcp_tool_descriptors` 하나를 로드한다. 버전 맵·멀티 테넌트 공용 프로세스는 초기 범위 밖.

### Instance API

`mcp.instance` — 단일 descriptors 봉투만 로드한다.

| 심볼 | 역할 |
|------|------|
| `McpPin(tenant_id, ontology_version, backend)` | 프로세스 핀 (`backend` ∈ `{hydra, puppy}`) |
| `McpInstance.from_descriptors(…, expected_pin=?)` | 핀·허용 목록·tools 적재; 버전 맵/리스트 거부; `expected_pin` 불일치 시 기동 실패 |
| `OntologyVersionMismatch` | 설정 핀 vs descriptors `ontology_version` (`error=ontology_version_mismatch`) |
| `McpInstanceError` | 빈 핀·`both`·멀티 인스턴스 등 |

## 구성

| 부분 | 설명 |
|------|------|
| Tool registry | 단일 descriptors 로드 |
| Guard | 허용 entity/relationship; Cypher 검증; Hydra `tenant_id` |
| Search router | `search_entities` 입력을 `loom` 또는 그래프 exact로 분기 (`McpInstance.supports_loom_index`) |
| Graph client | descriptors.`backend`에 따라 Hydra **또는** Puppy 하나만 |
| Node index client | **Hydra only** — Postgres `loom` (aura NS 우선, §1.13). Puppy 인스턴스에는 연결·호출하지 않음 |
| Tenant scope | 그래프·(Hydra) `loom` 모두 `tenant_id` 필수 |

## 도구

### `list_entity_types` / `list_relationship_types`

허용 목록 + `ontology_version` / `backend` 반환.

### `search_entities` (통합)

에이전트 API는 **하나**. 구현: `mcp.search.search_entities` + `resolve_search_route`.

| 신호 | 경로 |
|------|------|
| `filters`에 exact(`eq`) 있음 (query 병행 포함) | 그래프 백엔드 exact, 허용 `type` |
| `query`만 (filters 없음/빈) | Postgres `loom`: 이름·벡터, 기본 `status=Active`, 허용 `types[]` |
| 둘 다 | **고정:** exact/`graph`만 (loom 재순위는 후속) |

응답 통일(경로·백엔드 키 노출 금지): `{ "entities": [ { id, type, name, score? } ] }`.

- Hydra (`supports_loom_index=true`): `loom` + 그래프 둘 다 (`LoomIndexClient` / `GraphExactClient` 주입)
- Puppy (`supports_loom_index=false`): **`loom` 경로 없음** — exact/그래프만. `query`만(또는 loom으로 라우팅되는 신호)은 클라이언트를 호출하지 않고 `error=loom_unavailable`. `filters` exact(+ query 병행)는 그래프만

### `run_cypher`

온톨로지-가드 **읽기** Cypher. 구현: `mcp.cypher.run_cypher` + `GraphCypherClient`. 이웃·다홉·서브그래프도 이것으로 표현한다.

1. 쓰기(`CREATE`/`MERGE`/`DELETE`/`SET` 등)·프로시저(`CALL`/`LOAD` …) 거부
2. **무가드 raw 거부 (MATCH 패턴만):** 라벨 없는 노드·타입 없는 관계 브래킷·`-->` 등 무타입 shorthand — allowlist/`tenant_id` 우회 차단
3. 등장 라벨·관계 타입(유니온 `[:A|B]` 포함) ⊆ 허용 목록 (`ontology_guard_rejected` + 허용 목록 힌트)
4. Hydra: 라벨이 있는 노드 패턴에 `tenant_id: $tenant_id` 삽입·기존 값 덮어쓰기; params의 `tenant_id`는 핀 값으로 강제. Puppy는 삽입하지 않음
5. 통과 시에만 고정 백엔드로 실행 → `{ "records": [ … ] }`
6. 서버 상한: 가변 길이 `*` → `*1..MAX_DEPTH`(기본 3); `LIMIT` 없으면 `DEFAULT_LIMIT`(50), 있으면 `MAX_LIMIT`(100)으로 캡

무가드 raw Cypher 엔드포인트는 두지 않는다. 거부 경로 고정: `mcp/tests/test_unguarded_raw_write_reject.py`.

## 가드 실패

```json
{
  "error": "ontology_guard_rejected",
  "ontology_version": "0.1.0",
  "tenant_id": "demo",
  "message": "relationship type not allowed",
  "allowed_entity_types": ["Person", "Organization"],
  "allowed_relationship_types": ["WORKS_AT"]
}
```

## M4 파일럿 조회 스모크 (`mcp.query_smoke`)

Pipeline 배치와 **동일 핀** (`tenant_id=demo` · `ontology_version=0.1.0` · `backend=hydra`)으로 Stage2 도구를 한 번에 돌린다. live 드라이버는 포트 주입; 라이브러리 우선.

```python
from mcp.query_smoke import run_pilot_mcp_query_smoke
obs = run_pilot_mcp_query_smoke(
    ontology_path="ontology/pilot.yaml",
    catalog_path="tenants/demo/catalog.yaml",
    loom_client=…, graph_client=…, graph_cypher_client=…,
)
# obs.pin · entity_types · query_hit_count · filter_hit_count · cypher_record_count
```

| 심볼 | 역할 |
|------|------|
| `PILOT_MCP_PIN` / `PILOT_ONTOLOGY_VERSION` | 파일럿 핀 상수 (catalog와 불일치 시 거부) |
| `run_pilot_mcp_query_smoke` | compiler descriptors → `expected_pin` 로드 → list 표면 + `search_entities`(query·filters) + `run_cypher` |
| `QuerySmokeObservation` | 핀·허용 타입·히트 카운트 |

## 명시적 비범위

- 무가드 raw Cypher (가드 없는 임의 쿼리 실행)
- Cypher 쓰기·스키마 변경
- `get_neighbors` / `traverse` / `get_subgraph` (초기 제외; 후속 단축 도구로만 검토)
- 에이전트용 분리 도구 `search_nodes` (내부 경로일 뿐)
- `backend: both` / Hydra↔Puppy 교차 다홉
- 한 프로세스에서 다중 ontology_version 서빙
- 온톨로지 수정·Pipeline 트리거
- exact filters의 부분 일치·범위 연산 (후속; `query` 의미 검색과 별개)

## 향후 확장 (Defer): Action 도구

M0~M4 범위 밖. `run_cypher`의 읽기 전용 계약은 유지하고, 상태 변경·외부 연동은 별도 가드 도구로 분리한다.

- **도구(스케치):** `list_actions(entity_type?)`, `run_action(entity_type, action_name, id_keys?, params)`
- **가드:**
  1. `(entity_type, action_name)` ⊆ `mcp_tool_descriptors.actions` 검증 (미허용 시 거부 + 허용 목록 힌트)
  2. `requires_entity_key: true`면 `id_keys` 누락 거부, `tenant_id` 컨텍스트 강제 주입
  3. 바인딩된 API 어댑터(테넌트 `secret_ref`)로만 호출 — 임의 URL/DB 쓰기 불가
- **미결정 ([ROADMAP.md](../ROADMAP.md)):** 고위험 액션(`write`/`destructive`) 승인·`dry_run` 정책, 실행 전 그래프 내 엔티티 존재 여부 검증 강제 여부

## Commands

루트 `.venv` (Python ≥3.12).

```bash
# from repo root
source .venv/bin/activate
uv pip install -e ".[dev]"       # or: pip install -e ".[dev]"
pytest mcp/tests                 # instance pin · search_entities · puppy no-loom · run_cypher · unguarded/write reject · pilot query smoke
```



