# mcp — DESIGN

Stage2 에이전트 사용 **내부** 설계. 컴포넌트 간 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §1.6·§6.  
온톨로지·`id_keys`·중복 `hosts`: [tenants/DESIGN.md](../tenants/DESIGN.md).  
descriptors 산출: [compiler/DESIGN.md](../compiler/DESIGN.md) (M6).

---

## 0. 상태

| 시점 | 내용 |
|------|------|
| **M5** | 본 문서 = **To-Be 정본**. 실행 엔진 미구현 |
| **M6–M7** | compiler·pipeline이 멀티 스토어·`store_id`를 따름. MCP `search_entities` loom/exact 스코프 = **`store_id`** (As-Is 단일 스토어). `run_cypher` Hydra 주입은 아직 `tenant_id`(→ M8) |
| **M8** | `mcp/engine` 골격·플래너·bind join + **`tools.py` → `engine.execute_*`만**. As-Is `cypher.py`는 레거시 단위·smoke용 잔존(도구 SoR 아님) |

**As-Is 코드 (참고):** `McpPin(tenant_id, ontology_version)` + `StoreBinding[]` · 레거시 `cypher.run_cypher` 단일 Hydra 가드 속성명 `tenant_id`(멀티 스토어는 engine). 도구 SoR는 `tools.run_cypher` → `engine.execute_cypher_query`(Core IR·`store_id` 주입·bind join). `search_entities` 도구는 `engine.execute_search`.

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
    observe.py         # 쿼리셋 관측: unsupported_ratio · p95 parse_ms (② 트리거 입력)
  engine/
    __init__.py
    types.py           # Fragment, Plan, BindingRow, StoreRef, ExecLimits
    coverage.py        # hosts → 타입별 스토어 집합
    planner.py         # Core IR → Fragment[] · 경계 분할
    executor.py        # 푸시다운 · bind join · 해시 조인 · limit
    query.py           # 문자열 → parse/guard → execute_cypher · execute_search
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

도구 ↔ 엔진 경계: `tools`는 `engine.execute_search(...)` / `engine.execute_cypher_query(...)`만 호출한다 (내부에서 parse·guard 후 `execute_cypher`).  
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
3. `plan(ir, hosts) → Fragment[]` + `output_slots` — 동일 스토어 연속 홉 묶음; 경계에서만 분할; `produces`/`consumes` = `id_keys`.
4. `fragment.to_cypher()` + bind `UNWIND $bindings` — 예약 params 거부(`reserved_param`); 스토어 실행 입력.
5. `merge` / `project(output_slots)` — 중복 hosts·교차 조인; `props` 유지 후 RETURN 별칭 투영; 중간행 상한 초과는 실패.

임계(미지원 % · p95 ms)는 쿼리셋 확보 후 ROADMAP 결정 로그로 옮긴다.  
관측 API: `cypher_ir.observe` — `observe_queryset` / `summarize_parser_observation`이 `unsupported_ratio`·`p95_parse_ms`를 기록한다 (`dart_parser_queryset` 픽스처로 회귀; 실 로그 치환은 후속).

### 2.2 Core IR 스키마 (`cypher_ir/ast.py`)

읽기-core 노드만. **모든 노드는 `to_cypher() -> str`**. 백틱 식별자 없음([tenants/DESIGN.md](../tenants/DESIGN.md) 이름 규칙). 파서·가드는 별 모듈.

| 계층 | 타입 | 비고 |
|------|------|------|
| 원자 | `Param` · `StringLit` · `NumberLit` · `BoolLit` · `NullLit` · `Var` · `Prop` | `$name` / 리터럴 / `n.prop` |
| 식 | `Compare` (`=` `<>` `<` `>` `<=` `>=`) · `And` · `Or` · `Not` | |
| 패턴 | `NodePattern` · `RelPattern` (`out`/`in`/`both`, 타입 유니온 `A\|B`, 선택 `var_length` `*`/`*N`/`*a..b`) · `PathPattern` | |
| 절 | `Match(optional=)` · `Where` · `Unwind` · `With` · `Return` · `Proj` · `Query` | `Return.limit` · `With.where` 지원 |

`Query.clauses`를 공백 join한 문자열이 스토어 실행 입력 후보(가드·플래너 이후).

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

`allowed_*` = 테넌트 온톨로지. 푸시다운 대상은 **`stores[].hosts`** 로 좁힌다.  
`entities[].id_keys` → `BindingTuple`·`produces`/`consumes`; `properties` → IR 가드; `filterable` → search filters 가드; `relationships[].from/to` → 경로 분할; `default_direction`은 힌트만. 엔진은 온톨로지 YAML을 직접 읽지 않는다 (ARCHITECTURE §1.10).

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
5. Hydra 조각 emit 시: 라벨 노드에 `store_id: $store_id` 주입 (§8.2 파라미터 규칙)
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
BindingRow     = {
  type, keys: BindingTuple,
  props: map,              # 조각 RETURN/매핑에서 가져온 속성·별칭 값 (조인 후에도 유지)
  score?, store_id?        # store_id는 내부 추적용; 응답 기본 비노출
}

FragmentKind   = graph_cypher | loom_search | graph_exact
Fragment       = {
  store: StoreRef,
  kind: FragmentKind,
  ir?: CoreIR,             # graph_cypher: 소유 부분트리 → to_cypher()
  # loom_search / graph_exact: type?/types[] · query?/filters · limit
  consumes: BindingSlot[]  # 이전 조각에서 받을 id_keys
  produces: BindingSlot[]  # 다음 조각에 넘길 id_keys
}

# 최종 투영: 원본 RETURN 별칭 → 어느 행 필드에서 채울지
OutputSlot     = { alias: str, source: BindingRow.props key | keys field }
Plan           = {
  fragments: Fragment[],
  join_keys_between: ...,
  output_slots: OutputSlot[]   # project()가 records[{alias: value}] 로 직렬화
}
ExecLimits     = {
  default_limit: 50,
  max_limit: 100,
  max_depth: 3,
  bind_batch_size: 100,
  max_intermediate_rows: 5000
}
```

**투영 계약:** bind join 후에도 각 `BindingRow.props`에 해당 조각이 산출한 별칭·속성을 남긴다. 최종 `records`는 `Plan.output_slots`만 본다 — Frag0이 `id_keys`만 넘겨도, 후속 조각·조인 행의 `props`에서 `person`/`org` 등을 채운다. 슬롯에 값이 없으면 해당 키는 `null`.

**별칭 해석:** `AS`가 있으면 그 식별자. 없으면 `Var`→변수명, `Prop`→속성명(충돌 시 `{subject}_{name}` 등으로 유일화). 플래너 `output_slots`와 각 Fragment `RETURN … AS`가 **동일 별칭**을 쓰므로 `project`가 `props`에서 records를 채운다.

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
| `filters`만 (또는 filters+query) | 아래 exact 규칙. **`query`가 같이 오면 무시(드롭)** 하고 exact/`graph`만 실행 — loom 재순위 Defer. 드롭은 에러가 아님 |
| `filters` exact | 연산자는 **`eq`만**. `eq` 외(`gt`/`contains`/…) → `unsupported_filter_operator`. 필터 속성 ∉ `id_keys` ∪ `filterable` → `ontology_guard_rejected` |
| `query`만 (filters 없음/빈) | Hydra `loom_search`(`stores[]` 중 요청 타입을 호스팅하는 `hydra` 스토어들 조회 후 `id_keys` 병합). 해당 Hydra 스토어 없으면 `loom_unavailable` |
| `type`/`types[]` | 허용 목록 ∩ 요청; 공집합 → `ontology_guard_rejected` |
| 멀티 스토어 exact | 필터 속성 ⊆ `id_keys`∪`filterable`인 후보 타입을 `stores[].hosts.entities`로 라우팅해 실행 후 `(type, id_keys)` 병합·중복 제거 |
| `limit` | `ExecLimits`로 캡 |

---

## 8. 엔진 — 실행기 (bind join)

FedX/Comunica 스타일 **bound join**: 드라이버(왼쪽) 결과를 바인딩으로 삼아 다음 소스 쿼리에 푸시한다.

### 8.1 알고리즘 (요지)

```text
rows = empty
params = sanitize_user_params(user_params)   # §8.2
for i, frag in enumerate(plan.fragments):
  if i == 0:
    rows = execute(frag, params=params, limit=limits)
  else:
    keys = extract_id_keys(rows, frag.consumes)
    if keys empty:
      # OPTIONAL 경계: 왼쪽 행 유지·오른쪽 null (§8.2.1)
      # 필수 MATCH 경계: empty records
      rows = apply_optional_or_empty(rows, frag)
      continue
    batches = chunk(keys, bind_batch_size)
    next_rows = []
    for batch in batches:
      if len(next_rows) + estimated_batch > max_intermediate_rows:
        raise intermediate_limit_exceeded   # 부분 결과 없음
      bound = execute(frag, params=with_bindings(params, batch), limit=…)
      next_rows.extend(hash_join(rows, bound, on=frag.consumes, optional=frag.is_optional))
      if len(next_rows) > max_intermediate_rows:
        raise intermediate_limit_exceeded
    rows = next_rows
return project(rows, plan.output_slots, limit=response_limit)
```

`break`로 조기 종료·부분 성공하지 않는다. 상한 초과 = **즉시 `intermediate_limit_exceeded`**.

### 8.2 스토어별 바인딩 주입 · 파라미터

**예약 키 (사용자 `params`에 오면 거부 → `reserved_param`):** `store_id`, `bindings`, `tenant_id`(레거시).  
엔진이 Hydra 조각에 `$store_id`를 **항상 주입**하고, bind 단계에 `$bindings`를 **항상 주입**한다. 사용자 값으로 덮어쓰지 않는다.

**Hydra / Puppy Cypher 조각** (개념):

```cypher
UNWIND $bindings AS b
MATCH (n:Organization {store_id: $store_id, ext_id: b.ext_id})  -- id_keys 전개
-- … 푸시다운된 나머지 패턴 …
RETURN …
```

복합 `id_keys: [a, b]` → `b.a`, `b.b` 맵 필드.  
Puppy는 `store_id` 속성 주입 없음. 라벨·속성명은 Hydra와 동일한 온톨로지 이름 (compiler `puppy_schema` 이름 정규화 계약).

**loom_search:** `store_id` + types + query; 바인딩 후속이면 exact/그래프만 (의미 검색을 bind 루프에 넣지 않음 — M8 단순화).

#### 8.2.1 OPTIONAL MATCH · 빈 배치

- Fragment가 `OPTIONAL MATCH`에서 비롯되면 `frag.is_optional = true`.
- **빈 `keys` / 빈 batch:** 필수 MATCH → 결과 공집합. OPTIONAL → 왼쪽 `BindingRow`를 유지하고 optional 쪽 `props`/키는 `null`(드롭하지 않음).
- **batch 실행 후 미매칭:** 필수 → 해당 왼쪽 키는 조인에서 탈락. OPTIONAL → 왼쪽 행 유지 + 오른쪽 null.
- `UNWIND $bindings`에 빈 리스트를 보내지 않는다(빈 keys는 위 분기로 처리).

### 8.3 해시 조인·중복 제거 · 투영

- 조인 키 = `id_keys` 순서 튜플 (온톨로지 속성명).
- 조인 성공 행: 왼쪽·오른쪽 `props`를 **병합** (같은 별칭 충돌 시 오른쪽 우선; 고도화 Defer).
- 동일 키 다중 스토어(중복 hosts) → **한 행으로 dedupe** (`props`는 첫 비어 있지 않은 값 유지).
- `max_intermediate_rows` 초과 → `intermediate_limit_exceeded` (**부분 결과 없음**).
- `project`: `Plan.output_slots`만으로 `{ alias: value }` records 구성 (§6 투영 계약).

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
{ "entities": [ { "id": "…", "type": "Organization", "keys": { "ext_id": "00126380" }, "name": "…", "score": 0.9 } ] }
```

- `keys` (필수) = entity `id_keys` 속성 맵. bind join 시드·`run_cypher` params의 원천. Hydra loom 경로는 `loom.nodes.id_keys`에서 채운다 — [pipeline/DESIGN.md](../pipeline/DESIGN.md) 「MCP 소비 계약」.
- `id` = 표시·디듀프용 보조 문자열. **파싱해 조인하지 않는다** (키 값에 `:` 가능). 스토어 element id 노출 최소화.
- 경로·`store_id`·backend 키 **기본 비노출**.
- `filters`+`query` 동시: §7.3 — **query 드롭**, exact만; `eq` 외 연산자 → `unsupported_filter_operator`.

### 9.3 `run_cypher`

**요청:** `query`, `params?` (예약 키 `store_id`/`bindings`/`tenant_id` 금지 — `reserved_param`)  
**응답:**

```json
{ "records": [ { "person": "Ada", "org": "Acme" } ] }
```

- `records` 키 = 원본 RETURN 별칭 = `Plan.output_slots` (§6).
- 에이전트 패턴: **`search_entities` → `entities[].keys` → `run_cypher`**. 시드용 논리 키는 예약 이름이 아닌 params로 첫 Fragment에 전달 가능.

---

## 10. 스토어 클라이언트

| Client | backend | 연산 |
|--------|---------|------|
| `HydraGraphClient` | hydra | `POST /v1/graphs/default/query` 가드된 Cypher · exact MATCH. HydraDB v0.6.0 물리 정수 `id` 어댑터(`UNWIND $bindings`·`id_keys` 완전 일치를 `entity_physical_id` PK 조회로 변환) |
| `HydraLoomClient` | hydra | `loom.nodes` 이름/`halfvec` 코사인 검색 (`store_id`, `status='Active'`, `keys`=`id_keys` jsonb) |
| `PuppyGraphClient` | puppy | `POST /submitCypher` (Basic Auth, `parameters`) 가드된 Cypher · exact MATCH (`[{"Keys","Values"}]` 디코드, loom 없음) |
| `FederatedGraphExactClient` | multi | `store_id`별 `GraphExactClient` 맵으로 exact 조회 위임 |

`StoreClient.execute_fragment(query=..., params=...) -> rows`  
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
| `unsupported_filter_operator` | `search_entities` filters에 `eq` 외 연산자 |
| `reserved_param` | 사용자 params에 `store_id`/`bindings`/`tenant_id` |
| `ontology_guard_rejected` | 허용 밖 타입 · 필터 속성 ∉ `id_keys`∪`filterable` |
| `unguarded_raw_rejected` | 무타입 패턴 |
| `write_or_procedure_rejected` | 쓰기/프로시저 |
| `loom_unavailable` | query-only인데 Hydra loom 없음 |
| `coverage_miss` | hosts에 타입 없음 |
| `intermediate_limit_exceeded` | 중간 행 상한 (부분 결과 없음) |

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

- [x] `cypher_ir`: Core IR + `to_cypher` · 좁은 파서(`parse.py`) + `unsupported_cypher` reject (§14.1 픽스처)
- [x] IR visitor 가드 (`guard.py`: 온톨로지·무가드 raw·`reserved_param`·LIMIT/depth; 쓰기/CALL은 parse reject); As-Is `cypher.py` 위임은 engine 착수 시
- [x] `engine` 골격 + `StoreClient` protocol (테스트 Fake)
- [x] planner: IR → Fragment + `output_slots`; 동일 스토어 푸시다운 1조각; 경계에서만 분할 (`produces`/`consumes`=`id_keys`)
- [x] executor: `to_cypher` · bind batch · hash join · props 병합 · `project(output_slots)` (무별칭 RETURN 유일화 · Frag0 props 보존 회귀 `test_engine_projection.py`)
- [x] `max_intermediate_rows` → `intermediate_limit_exceeded` (부분 결과 없음; 회귀 `test_engine_intermediate_limit.py`)
- [x] `reserved_param`(executor 진입 거부 완료) · 중복 hosts 병합(`stage` 평행 Fragment · `dedupe_by_keys` / `dedupe_by_keys_and_props`) · bind batch/`max_intermediate_rows`
- [x] OPTIONAL 빈 키/미매칭 회귀 보강 (`test_engine_optional_left_bind.py`; continuation OPTIONAL이 seed를 오염시키지 않음 · batch-scoped left join)
- [x] Hydra 조각 `store_id` 주입 (`Fragment.to_cypher`; As-Is `cypher.py` `tenant_id` 경로 잔존 → 도구 위임 시 제거)
- [x] `tools.py`: `run_cypher`/`search_entities`/`list_*` → `engine.execute_cypher_query` / `execute_search`만; UNION 절 reject · 교차는 bind join(조각 Cypher에 UNION 없음)
- [x] `search_entities`: 응답 `keys` 필수 · filters+query → query 드롭 · `eq` 외 → `unsupported_filter_operator` · 필터 속성 ∉ `id_keys`∪`filterable` → `ontology_guard_rejected` (`test_search_entities_filter_guard.py`)
- [x] MCP 핀 = tenant + ontology_version; `stores[]`/`store_catalogs` 핀 불일치 → `ontology_version_mismatch` 기동 거부 (`test_instance_pin.py`)
- [x] Puppy loom 경로 거부 유지 (`test_puppy_no_loom_path.py` · 계약 `test_puppy_loom_path_rejected_via_tools`)
- [x] 가드/reject 회귀 + dart 2-store fixture (`test_m8_contract_round_trip_bind_reject_dart.py`)
- [x] 쿼리셋 관측 훅(미지원 비율·파서 지연) — ② 트리거 입력 (`cypher_ir/observe.py` · `test_parser_queryset_observe.py`)

### 14.1 `cypher_ir/parse.py` 첫 픽스처 (5–10개, §2.1 계약 잠금)

구현 직전/착수 시 아래를 최소로 둔다.

| # | 케이스 | 기대 |
|---|--------|------|
| 1 | 단일 `MATCH…RETURN` | parse→IR→`to_cypher` round-trip |
| 2 | `OPTIONAL MATCH` | IR 보존 · optional fragment 플래그 |
| 3 | 복합 `id_keys` 패턴/필터 | BindingTuple 순서 유지 |
| 4 | `LIMIT` 미지정 | 가드 후 `DEFAULT_LIMIT` 주입 |
| 5 | `LIMIT` > `MAX_LIMIT` | **캡** (`MAX_LIMIT=100`, As-Is와 동일; reject 아님) |
| 6 | params에 `store_id`/`bindings` | `reserved_param` |
| 7 | 쓰기/`CALL` | `write_or_procedure_rejected` / `unsupported_cypher` |
| 8 | Core 밖 구문 | `unsupported_cypher` (부분 통과 없음) |

---

## 15. Commands

```bash
.venv/bin/pytest -q mcp/tests
# 라이브 멀티 스토어 스모크 (포트포워드: Hydra :8443, Puppy :8081, 선택 aura-pg :5432)
.venv/bin/python -m mcp.live_smoke --tenant-id dart --hydra-url http://localhost:8443 --puppy-url http://localhost:8081
```

As-Is 스모크 경로(문서):

```text
tenants/demo/ontology.yaml
tenants/demo/stores/hydra/catalog.yaml
```
