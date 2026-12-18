# mcp — DESIGN

Stage2 에이전트 사용 **내부** 설계. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §6.

## 상태: M5 As-Is vs M8 To-Be

| 시점 | 내용 |
|------|------|
| **M5 (현재)** | 계약·디렉터리·descriptors **골격·인터페이스**. 아래 To-Be(`engine`)는 목표 구조. **실행 엔진 미구현** |
| **M6–M7** | compiler/pipeline이 멀티 스토어·`store_id`를 따름. MCP 런타임은 단일 백엔드 As-Is일 수 있음 |
| **M8** | `mcp/engine` 구현. `search_entities` / `run_cypher` 진입점은 엔진만 호출 |

현행 코드(As-Is): 인스턴스 1 = tenant + ontology_version + **backend 1**. Hydra 가드 키는 아직 `tenant_id`(런타임 이전은 M7–M8).

## 역할

온톨로지-가드된 질의 표면을 제공한다. 에이전트 최소 집합은 **`list_*` + `search_entities` + `run_cypher`** 뿐이다. 에이전트에게 스토어를 나누지 않는다.

## 배포 모델 (To-Be, M8)

**인스턴스 1 = 테넌트 1 + `ontology_version` 1** (하위 스토어 N).  
기동 시 테넌트 `mcp_tool_descriptors`(스토어 목록·`hosts`) + ontology SSOT 핀을 로드한다. store catalog `ontology_version` ≠ SSOT → **기동 거부**.

### Instance API (As-Is 유지 → M8에서 확장)

| 심볼 | 역할 |
|------|------|
| `McpPin(tenant_id, ontology_version, backend)` | **As-Is** 프로세스 핀 |
| `McpPin(tenant_id, ontology_version)` + stores | **To-Be** 테넌트 핀 |
| `McpInstance.from_descriptors(…, expected_pin=?)` | 핀·허용 목록·tools 적재 |
| `OntologyVersionMismatch` | 핀 vs SSOT/descriptors |

## 구성

| 부분 | 설명 |
|------|------|
| Tool registry | descriptors 로드 (도구 스키마·호출 진입점) |
| Guard | 허용 entity/relationship; Cypher 검증; Hydra **`store_id`**(To-Be; As-Is=`tenant_id`) |
| **`engine` (To-Be, M8)** | AST/패턴 분할 · 푸시다운 · 바인딩 전달 · 해시 조인 · 다홉. 도구 레이어와 **모듈 분리** |
| Search / Graph clients | 스토어별 Hydra(`loom`+그래프) / Puppy(그래프 only) |
| Tenant scope | 테넌트 온톨로지; 쓰기/조회 스코프는 **`store_id`** |

## 페더레이션 엔진 (To-Be, M8)

UNION-only로 교차 스토어 결과를 끝내지 않는다.

1. **동일 스토어 연속 홉 푸시다운** — 스토어가 단독 처리할 수 있는 노드·엣지·필터는 한 쿼리로 묶어 중간 후보를 줄인다. 홉마다 쪼개지 않는다.
2. **바인딩 추출·파라미터 주입** — 1단계 결과에서 `id_keys` 튜플을 뽑아 다음 스토어 쿼리에 `UNWIND`/`IN` 등으로 전달.
3. **교차 조인·다홉 조합** — 조인 키(`id_keys`) 기준 해시 조인·매칭 후 후속 홉 연결. 최종 결과를 MCP 응답 형태로 반환.
4. **중복 `hosts`** — 동일 타입이 여러 스토어에 있으면 **양쪽 조회 후 `id_keys` 병합·중복 제거**. `hosts.priority` Defer.
5. **중간 결과 크기** — 배치 크기·상위 limit·필터 선적용(상세 수치는 구현 시 ROADMAP/테스트로 고정).

교차 조인 키·mappings 정규화: [ontology/DESIGN.md](../ontology/DESIGN.md).

## 도구

### `list_entity_types` / `list_relationship_types`

허용 목록 + `ontology_version` 반환. (As-Is는 `backend`도 반환.)

### `search_entities` (통합)

| 신호 | 경로 (개념) |
|------|-------------|
| `filters` exact | 그래프 exact; `hosts`에 있는 스토어로 라우팅 |
| `query`만 | Hydra `loom`(의미/이름); Puppy만이면 `loom_unavailable` |
| 둘 다 | exact/그래프 우선 (loom 재순위는 후속) |

**To-Be:** 엔진이 라우팅·병합. 응답 통일: `{ "entities": [ { id, type, name, score? } ] }` (스토어 키 불필요 노출 최소화; 필요 시 provenance는 후속).

### `run_cypher`

온톨로지-가드 **읽기** Cypher.

**As-Is:** 단일 백엔드; Hydra에 `tenant_id` 삽입.  
**To-Be:** 엔진이 분할·푸시다운·경계 조인; Hydra 구간에 `store_id` 강제.

거부: 쓰기·프로시저·무가드 raw·허용 밖 라벨/관계.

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

**As-Is 경로** (M8 전). M5 이후 문서상 ontology/catalog 경로는:

```text
tenants/demo/ontology.yaml
tenants/demo/stores/hydra/catalog.yaml
```

런타임 스모크가 새 경로를 읽는 것은 M6+ (현재 코드는 구 경로를 가리킬 수 있음).

## 명시적 비범위

- 무가드 raw Cypher · Cypher 쓰기
- UNION-only로 교차 스토어 다홉/조인을 “완료”로 간주하는 것
- 한 프로세스에서 다중 ontology_version 서빙
- `hosts.priority` (Defer)
- Action 도구 (Defer)

## Commands

```bash
source .venv/bin/activate
uv pip install -e ".[dev]"
pytest mcp/tests
```
