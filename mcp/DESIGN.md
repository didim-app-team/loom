# mcp — DESIGN

Stage2 에이전트 사용 **내부** 설계. 컴포넌트 간 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §1.6·§6.  
온톨로지·`id_keys`·중복 `hosts`: [tenants/DESIGN.md](../tenants/DESIGN.md).  
descriptors 산출: [compiler/DESIGN.md](../compiler/DESIGN.md) (M6).

---

## 0. 상태

| 시점 | 내용 |
|------|------|
| **M5** | 본 문서 = **To-Be 정본**. 실행 엔진 미구현 |
| **M6–M7** | compiler·pipeline이 멀티 스토어·`store_id`를 따름. MCP 런타임은 단일 백엔드 **As-Is**일 수 있음 |
| **M8** | `mcp/engine` 구현. 도구 진입점은 엔진만 호출 |

**As-Is 코드 (참고):** `McpPin(tenant_id, ontology_version, backend)` · 단일 `GraphCypherClient` · Hydra 가드 속성명 `tenant_id`. To-Be로 교체 대상이다.

---

## 1. 역할과 불변 원칙

1. 에이전트에게 **테넌트 온톨로지 하나의 질의 표면**만 노출한다. 스토어·Hydra/`loom`/Puppy를 고르게 하지 않는다.
2. 최소 도구: **`list_entity_types` · `list_relationship_types` · `search_entities` · `run_cypher`**.
3. **읽기 전용.** 무가드 raw Cypher·쓰기·프로시저 없음.
4. **교차 스토어는 UNION-only로 “완료”하지 않는다.** 다홉·공통키 조인은 엔진이 바인딩 조인(bind join)으로 수행한다.
5. 교차 조인 키 = 온톨로지 entity **`id_keys`** (단일·복합). 내부 그래프 element id로 조인하지 않는다.
6. Hydra 구간 격리 키 = **`store_id`** (저장소 속성/PK). catalog의 `tenant_id`는 메타만.

---

## 2. 패키지·모듈 구조 (To-Be)

```
mcp/src/mcp/
  instance.py          # 핀·descriptors 로드·기동 검증
  tools.py             # MCP 도구 스키마·핸들러 (얇은 진입점)
  search.py            # search_entities 신호 해석 → engine에 위임
  cypher_ir/           # ① Core IR (M8 기본)
    ast.py             # IR 노드 + to_cypher()
    parse.py           # 좁은 렉서+재귀하강 → IR; 미지원 → reject
    guard.py           # IR visitor: 온톨로지·읽기전용·LIMIT/depth
  engine/
    __init__.py
    types.py           # Fragment, Plan, BindingRow, StoreRef, ExecLimits
    coverage.py        # hosts → 타입별 스토어 집합
    planner.py         # Core IR → Fragment[] · 경계 분할
    executor.py        # 푸시다운 · bind join · 해시 조인 · limit
    join.py            # id_keys 튜플 키 · merge/dedupe
    clients.py         # StoreClient · HydraGraph · HydraLoom · PuppyGraph
```

| 계층 | 책임 | 비책임 |
|------|------|--------|
| **tools** | MCP 프로토콜·인자 검증·응답 JSON | 계획·조인 |
| **cypher_ir** | Core 파스·`to_cypher`·온톨로지 가드 | 스토어 I/O |
| **engine.planner** | IR을 스토어 조각으로 분할·푸시다운 묶음 | 원문 정규식 파싱 |
| **engine.executor** | 조각 `to_cypher` 실행·바인딩·조인·상한 | 온톨로지 편집 |
| **clients** | 스토어별 드라이버 | 페더레이션 정책 |

도구 ↔ 엔진 경계: `tools`는 `engine.execute_search(...)` / `engine.execute_cypher(...)`만 호출한다.  
As-Is `cypher.py` 정규식 가드는 M8에서 **`cypher_ir`로 대체**한다.

### 2.1 Cypher 파서·IR 전략 (확정)

에이전트 표면 = **openCypher core 읽기** (MATCH · OPTIONAL MATCH · WHERE · WITH · RETURN · 최소 UNWIND · 비교/논리 · `$param`/리터럴).  
가드·푸시다운·역직렬화는 **문자열/정규식이 아니라 Core IR** 위에서만 한다.

| 단계 | 내용 | 언제 |
|------|------|------|
| **① 지금 (M8 기본)** | loom **Core IR** + 좁은 파서(렉서+재귀하강 등) + **미지원 구문 명시적 reject** (`unsupported_cypher`). 노드마다 `to_cypher()`. 분할·병합·bind join **엔드투엔드 계약을 IR로 먼저 고정** | M8 착수 |
| **② 전환** | Core IR **유지** · 프론트만 Rust openCypher(또는 동등) 파서 → IR 하향 · **PyO3** | DART/테넌트 **실 쿼리셋**에서 미지원 비율이 높거나 파서 지연이 병목일 때 |
| **③ 이후** | MCP/engine **전체 Rust** 재작성 | M8 **안정화 이후**에만 검토 |

**비기본(won't as default):** Scala `opencypher/front-end`, 거대 ANTLR 파스 트리에 직접 rewrite 붙이기, 전체 스펙 AST를 loom 내부 IR 없이 쓰는 것.

**①에서 고정할 계약 (테스트로 고정):**

1. `parse(src) → CoreIR | reject` — 부분 성공으로 미지원을 삼키지 않음.
2. `guard(ir, ontology) → ok | reject` — 라벨·관계·속성·쓰기 차단·LIMIT/depth.
3. `plan(ir, hosts) → Fragment[]` — 동일 스토어 연속 홉 묶음; 경계에서만 분할; `produces`/`consumes` = `id_keys`.
4. `fragment.to_cypher()` + bind `UNWIND $bindings` — 스토어 실행 입력.
5. `merge(rows, id_keys)` — 중복 hosts·교차 조인 결과.

임계(미지원 % · p95 ms)는 쿼리셋 확보 후 ROADMAP 결정 로그로 옮긴다.

---

## 3. 배포·핀·descriptors

### 3.1 인스턴스

**1 프로세스 = 테넌트 1 + `ontology_version` 1** (스토어 N).  
멀티 온톨로지 버전 맵 서빙 없음.

```text
McpPin(tenant_id, ontology_version)
  + StoreBinding[]  # store_id, backend, hosts, clients
```

기동 실패 조건:

| 조건 | error |
|------|--------|
| descriptors `ontology_version` ≠ 핀 | `ontology_version_mismatch` |
| 어떤 store catalog 핀 ≠ SSOT | `ontology_version_mismatch` (기동 거부) |
| stores 빈 목록 | `invalid_instance_pin` |
| Hydra store에 loom client 누락 등 | `invalid_instance_pin` |

### 3.2 descriptors 봉투 (compiler M6 산출)

```json
{
  "ontology_version": "0.1.0",
  "tenant_id": "dart",
  "stores": [
    {
      "store_id": "hydra",
      "backend": "hydra",
      "hosts": {
        "entities": ["Person", "Organization"],
        "relationships": ["WORKS_AT"]
      }
    },
    {
      "store_id": "puppy",
      "backend": "puppy",
      "hosts": {
        "entities": ["Person", "Organization"],
        "relationships": ["WORKS_AT"]
      }
    }
  ],
  "allowed_entity_types": ["Person", "Organization"],
  "allowed_relationship_types": ["WORKS_AT"],
  "filter_operators": ["eq"],
  "tools": ["list_entity_types", "list_relationship_types", "search_entities", "run_cypher"]
}
```

`allowed_*` = 테넌트 온톨로지. 푸시다운 대상은 **`stores[].hosts`** 로 좁힌다.

---

## 4. 요청 수명주기

```mermaid
flowchart TD
  Agent[Agent]
  Tools[tools_handlers]
  Guard[guard_validate]
  Plan[engine_planner]
  Exec[engine_executor]
  S1[store_client_A]
  S2[store_client_B]
  Agent --> Tools
  Tools --> Guard
  Guard -->|reject| Agent
  Guard --> Plan
  Plan --> Exec
  Exec -->|pushdown_fragment| S1
  Exec -->|bind_join_next| S2
  Exec -->|merge_records| Tools
  Tools --> Agent
```

1. **tools** — 인자 파싱·기본 limit.
2. **guard** — 읽기 전용·라벨/관계 ⊆ 허용 목록·무가드 raw 거부. (Cypher는 조각 분할 *전*에 전역 심볼 검사; 분할 후 Hydra 조각에 `store_id` 주입은 executor.)
3. **planner** — 커버리지·연속 동일 스토어 묶음·경계 표시.
4. **executor** — 조각 실행 → 바인딩 추출 → 다음 조각 파라미터 주입 → 조인 → 응답 상한.
5. **tools** — 통일 JSON 반환 (스토어 식별자 기본 비노출; provenance는 Defer).

---

## 5. 가드 (공통) — Core IR visitor

적용 순서 (거부 시 즉시 반환). **M8:** 원문 정규식이 아니라 **Core IR** 순회.

1. 파스 실패·Core 밖 구문 → `unsupported_cypher` (**명시적 reject**, 부분 통과 금지)
2. 쓰기/DDL/프로시저 노드 (`CREATE`/`MERGE`/`DELETE`/`SET`/`CALL`/…) → `write_or_procedure_rejected`
3. 무타입 관계·라벨 없는 노드(가드 정책상 금지) → `unguarded_raw_rejected`
4. 등장 라벨·관계·(정책상) 속성 ⊈ 온톨로지/`allowed_*` → `ontology_guard_rejected` (+ 허용 목록 힌트)
5. Hydra 조각 emit 시: 라벨 노드에 `store_id: $store_id` 주입. params의 `store_id` 고정
6. 가변 길이 `*` → depth 상한 `MAX_DEPTH`(기본 3); `LIMIT` 없으면 `DEFAULT_LIMIT`(50), 있으면 `MAX_LIMIT`(100) 캡

As-Is `cypher.py`는 단계 5가 `tenant_id` 문자열 주입이다 → M8에서 폐기.

가드 실패 예:

```json
{
  "error": "ontology_guard_rejected",
  "ontology_version": "0.1.0",
  "tenant_id": "dart",
  "message": "relationship type not allowed",
  "allowed_entity_types": ["Person", "Organization"],
  "allowed_relationship_types": ["WORKS_AT"]
}
```

---

## 6. 엔진 — 자료구조

```text
StoreRef       = { store_id, backend ∈ {hydra, puppy} }
BindingTuple   = ordered values of entity.id_keys   # 온톨로지 속성명 기준
BindingRow     = { type, keys: BindingTuple, props?, score?, store_id? }

FragmentKind   = graph_cypher | loom_search | graph_exact
Fragment       = {
  store: StoreRef,
  kind: FragmentKind,
  # graph_cypher: cypher_text + param_names (바인딩 슬롯)
  # loom_search / graph_exact: type?/types[] · query?/filters · limit
  consumes: BindingSlot[]   # 이전 조각에서 받을 id_keys
  produces: BindingSlot[]   # 다음 조각에 넘길 id_keys
}

Plan           = { fragments: Fragment[], join_keys_between: ... }
ExecLimits     = {
  default_limit: 50,
  max_limit: 100,
  max_depth: 3,
  bind_batch_size: 100,      # UNWIND/IN 배치 (M8 구현 시 테스트로 고정)
  max_intermediate_rows: 5000
}
```

---

## 7. 엔진 — 플래너

### 7.1 커버리지 (`coverage.py`)

```text
entity_type → set[store_id]
relationship_type → set[store_id]
```

- `hosts`에 없는 타입 패턴 → 그 스토어로 푸시다운하지 않음.
- 타입이 어떤 스토어에도 없으면 → `coverage_miss` (계획 실패).
- **중복 hosts:** 해당 타입의 초기 시드/단일 노드 조회는 **모든 후보 스토어**에서 실행 후 `id_keys`로 병합·중복 제거. (`hosts.priority` Defer.)

### 7.2 `run_cypher` 분할 규칙

입력: **가드 통과 Core IR** + 테넌트 온톨로지 + coverage. (원문 문자열을 직접 쪼개지 않음.)

1. IR의 MATCH 경로를 **노드·관계 단위 hop**으로 나열한다.
2. 각 hop에 커버리지로 **후보 store 집합**을 붙인다.
3. **연속 hop의 후보 교집합이 비어 있지 않고 동일 store로 고정 가능**하면 한 `Fragment`(푸시다운 묶음)로 합친다.  
   → 스토어 경계가 바뀔 때만 분할한다. (홉마다 쪼개지 않음.)
4. 경계에서 `produces`/`consumes` = 경계 노드의 entity `id_keys`.
5. 한 hop의 후보가 여러 store(중복 hosts)이고 이전 바인딩이 없으면: **평행 Fragment** → 결과 `id_keys` 병합 후 다음 단계.
6. 이전 바인딩이 있으면: 바인딩을 **각 후보 store에 bind join**으로 주입하고 결과 병합.
7. 각 Fragment는 소유 IR 부분트리에 대해 **`to_cypher()`** 로만 백엔드 문자열을 만든다.

단일 스토어로 전 패턴이 끝나면 Fragment 1개 = 단일 푸시다운.

### 7.3 `search_entities` 계획

| 입력 신호 | 계획 |
|-----------|------|
| `filters`에 exact(`eq`) (query 병행 포함) | `graph_exact` Fragment(들): `hosts`에 해당 `type`인 스토어. 중복 hosts면 평행 후 `id_keys` dedupe |
| `query`만 | Hydra 스토어의 `loom_search`만. 테넌트에 Hydra 스토어가 없으면 `loom_unavailable` |
| `type`/`types[]` | 허용 목록 ∩ 요청; 교집합 공집합이면 가드 거부 |
| `limit` | `ExecLimits`로 캡 |

둘 다 있으면 **고정:** exact/`graph`만 (loom 재순위 Defer).

---

## 8. 엔진 — 실행기 (bind join)

FedX/Comunica 스타일 **bound join**: 드라이버(왼쪽) 결과를 바인딩으로 삼아 다음 소스 쿼리에 푸시한다.

### 8.1 알고리즘 (요지)

```text
rows = empty
for i, frag in enumerate(plan.fragments):
  if i == 0:
    rows = execute(frag, params=user_params, limit=limits)
  else:
    keys = extract_id_keys(rows, frag.consumes)
    if keys empty: return empty
    batches = chunk(keys, bind_batch_size)
    next_rows = []
    for batch in batches:
      if len(next_rows) >= max_intermediate_rows: break
      bound = execute(frag, params={**user_params, bindings: batch}, limit=…)
      next_rows.extend(hash_join(rows, bound, on=frag.consumes))
    rows = next_rows
return project(rows, limit=response_limit)
```

### 8.2 스토어별 바인딩 주입

**Hydra / Puppy Cypher 조각** (개념):

```cypher
UNWIND $bindings AS b
MATCH (n:Organization {store_id: $store_id, ext_id: b.ext_id})  -- id_keys 전개
-- … 푸시다운된 나머지 패턴 …
RETURN …
```

복합 `id_keys: [a, b]` → `b.a`, `b.b` 맵 필드.  
Puppy는 `store_id` 속성 주입 없음(가상 그래프); 논리 키만 mappings 정규화명으로 매칭.

**loom_search:** `store_id` + types + query; 바인딩 후속이면 exact/그래프 조각으로만 이어감(의미 검색을 바인딩 루프에 넣지 않음 — M8 단순화).

### 8.3 해시 조인·중복 제거

- 조인 키 = `id_keys` 순서 튜플 (온톨로지 속성명).
- 동일 키 다중 스토어 → **한 행으로 dedupe** (props 충돌 시 첫 비어 있지 않은 값 유지; 충돌 정책 고도화 Defer).
- `max_intermediate_rows` 초과 → `intermediate_limit_exceeded` (부분 결과 반환하지 않음 — 실패 명확화).

### 8.4 UNION과의 차이

| | UNION-only | 본 엔진 |
|--|------------|---------|
| 스토어 A에서 찾은 키로 B 조회 | 불가 | bind join |
| A→B→C 다홉 | 불가 | 조각 체인 |
| 동일 스토어 다홉 | 각 hop 왕복 가능 | **한 Fragment로 푸시다운** |

---

## 9. 도구별 동작

### 9.1 `list_entity_types` / `list_relationship_types`

descriptors `allowed_*` + `ontology_version` (+ To-Be: store 개수 메타 가능, 필수는 아님).

### 9.2 `search_entities`

**요청:** `query?`, `type?`/`types[]?`, `filters?`, `limit?`  
**응답:**

```json
{ "entities": [ { "id": "…", "type": "Organization", "name": "…", "score": 0.9 } ] }
```

- `id` = 가능하면 `id_keys`를 안정 직렬화한 논리 id (스토어 element id 노출 최소화).
- 경로·`store_id`·backend 키 **기본 비노출**.

### 9.3 `run_cypher`

**요청:** `query`, `params?`  
**응답:**

```json
{ "records": [ { "person": "Ada", "org": "Acme" } ] }
```

에이전트 패턴: **`search_entities` → 시드 id_keys → `run_cypher`**.  
엔진이 시드 params를 첫 Fragment에 넣을 수 있게 `params`에 논리 키를 받는 것을 허용한다(기존 As-Is와 호환).

---

## 10. 스토어 클라이언트

| Client | backend | 연산 |
|--------|---------|------|
| `HydraGraphClient` | hydra | 가드된 Cypher · exact MATCH |
| `HydraLoomClient` | hydra | `loom.nodes` 이름/벡터 검색 (`store_id`, status=Active) |
| `PuppyGraphClient` | puppy | 가드된 Cypher · exact (loom 없음) |

`StoreClient.execute_fragment(frag, params) -> rows`  
Puppy에서 `loom_search` kind가 오면 클라이언트를 호출하지 않고 `loom_unavailable`.

---

## 11. 예: 테넌트 `dart` (hydra + puppy)

시나리오: Puppy에 정형 `Organization`/`Person`, Hydra에 공시 문서에서 추출한 동일 `ext_id` 엔티티·관계가 있다고 가정. 둘 다 `hosts`에 `Organization` 등.

**질의 (개념):** Puppy에서 회사 코드로 Organization을 찾고, 그 `ext_id`로 Hydra에서 연결 Person을 조회.

1. Guard: 라벨·관계 허용.
2. Planner:  
   - Frag0: `puppy` / `graph_exact` or cypher `MATCH (o:Organization {ext_id: $ext_id})`  
   - Frag1: `hydra` / cypher `UNWIND $bindings AS b MATCH (o:Organization {store_id:$store_id, ext_id:b.ext_id})-[:WORKS_AT]-(p:Person) …`  
   (실제 방향·패턴은 사용자 Cypher; 경계는 Organization `id_keys=[ext_id]`.)
3. Executor: Frag0 결과 → `ext_id` 배치 → Frag1 bind join → records.

동일 스토어 안 `(a)-[:R]->(b)-[:S]->(c)` 이면 Frag 하나로 푸시다운.

---

## 12. 에러 코드 (요약)

| error | 언제 |
|-------|------|
| `ontology_version_mismatch` | 기동·핀 불일치 |
| `invalid_instance_pin` | 빈 스토어·잘못된 backend |
| `unsupported_cypher` | Core IR 밖 구문·파스 실패 (명시적 reject) |
| `ontology_guard_rejected` | 허용 밖 타입 |
| `unguarded_raw_rejected` | 무타입 패턴 |
| `write_or_procedure_rejected` | 쓰기/프로시저 |
| `loom_unavailable` | query-only인데 Hydra loom 없음 |
| `coverage_miss` | hosts에 타입 없음 |
| `intermediate_limit_exceeded` | 중간 행 상한 |

---

## 13. 명시적 비범위 (Defer / won't)

- Cypher 쓰기·스키마 변경·무가드 raw
- UNION-only로 교차 다홉 완료 처리
- `hosts.priority`
- 한 프로세스 다중 `ontology_version`
- `get_neighbors` / `traverse` / `get_subgraph` 단축 도구
- Action 도구
- loom 재순위·cross-store cost-based 플랜 선택 — 필요 시 이후
- 결과 provenance(`store_id` 주석) — 필요 시 이후
- **M8 기본 경로에서:** ANTLR/Scala front-end를 파서 기본으로 쓰기; 전체 스펙 AST에 직접 rewrite
- **②·③:** ROADMAP Defer (Rust/PyO3 파서, MCP 전체 Rust) — §2.1 트리거

---

## 14. M8 구현·테스트 체크리스트

- [ ] `cypher_ir`: Core IR + `to_cypher` + 좁은 파서 + `unsupported_cypher` reject
- [ ] IR visitor 가드 (온톨로지·쓰기 차단·LIMIT/depth); As-Is `cypher.py` 경로 제거/위임
- [ ] `engine` 골격 + `StoreClient` fake
- [ ] planner: IR → Fragment; 단일 스토어 = 1조각; 경계에서만 분할
- [ ] executor: `to_cypher` · bind batch · hash join · `id_keys` dedupe
- [ ] 중복 hosts 평행 조회 + 병합
- [ ] Hydra `store_id` 주입 (As-Is `tenant_id` 제거)
- [ ] Puppy loom 경로 거부 유지
- [ ] 가드/reject 회귀 + dart 2-store fixture
- [ ] 쿼리셋 관측 훅(미지원 비율·파서 지연) — ② 트리거 입력

---

## 15. Commands

```bash
source .venv/bin/activate
uv pip install -e ".[dev]"
pytest mcp/tests
```

As-Is 스모크 경로(문서):

```text
tenants/demo/ontology.yaml
tenants/demo/stores/hydra/catalog.yaml
```
