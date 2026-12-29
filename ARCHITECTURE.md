# ARCHITECTURE.md

loom의 컴포넌트 *간* 불변 계약과 인터페이스 형태. 컴포넌트 *내부*는 각 `DESIGN.md`를 본다.

이번 저장소는 리부트다. 이전 코드·스택을 전제로 하지 않는다.

## 1. 계약사항

1. **온톨로지가 중심이다.** SPA·스킬·MCP·인스턴스 추출은 같은 테넌트 공통 온톨로지에 정렬된다.
2. **테넌트 1 = 도메인 1 = 공통 온톨로지 1.** 온톨로지 런타임 정본은 메타데이터 DB다. YAML은 import/export용이다.
3. **온톨로지는 두 레벨이다.** 하향 도메인 온톨로지와 상향 스토어 스키마를 분리하고, 그 사이를 스토어별 매핑으로 잇는다. 논리 온톨로지에 라벨·테이블·DB 방언을 넣지 않는다.
4. **테넌트 아래 스토어는 복수다.** 스토어마다 그래프 DB 종류가 달라도 된다. 같은 도메인 타입이 여러 스토어에 있어도 된다. 스토어는 자기 접속 정보와 그 DB 안의 영역 하나(데이터베이스·그래프·스키마·컬렉션)를 갖고, 매핑은 그 영역 안의 이름만 가리킨다. 접속 비밀은 암호화해 저장하고 다시 내보내지 않는다.
5. **에이전트·SPA는 도메인 이름만 본다.** 스토어 라벨·방언·내부 element id는 매핑 뒤에 숨긴다. SPA의 매핑 화면만 스토어 이름을 보여 준다.
6. **교차 스토어 조인 키는 도메인 식별 키다.** 같은 테넌트·같은 타입이면 스토어가 달라도 같은 원천 식별자다. 내부 그래프 id로 조인하지 않는다.
7. **MCP는 백엔드 프로세스에 같이 둔다.** REST `/api`와 MCP `/mcp`가 메타데이터·그래프 어댑터를 공유한다. 프로세스 1개가 여러 테넌트를 서비스한다. 각 MCP 요청은 `tenant_id`로 테넌트 1 + 온톨로지 버전 1 + 그 테넌트 스토어 N을 고른다.
8. **MCP는 Tool과 Resource를 같이 준다.** Resource는 읽기 전용 메타데이터·스킬 본문이다. 인스턴스 조회는 Tool이다. 그래프 전체를 Resource로 덤프하지 않는다.
9. **질의는 OpenCypher 읽기 코어다.** 레벨 1은 MCP 공개 계약, 레벨 2는 스토어 실행 능력이다. 쓰기·프로시저·무가드 raw Cypher는 거부한다. 1차 공개 범위는 M7a 다음 M7b다.
10. **질의 실행은 검증 → 매핑 rewrite → 동일 스토어 pushdown → 경계 bind join → 식별 키 merge → 도메인 투영이다.** UNION만으로 교차 스토어를 끝내지 않는다. 중간 행 상한, 핀 불일치, 요청 속성 미매핑이면 부분 결과 없이 실패한다.
11. **그래프 DB 적재는 loom 범위 밖이다.** 비정형 원천의 인스턴스 추출은 `instance-extract/` CLI가 테넌트 원문 로더로 원문을 읽고 현재 온톨로지로 인스턴스를 뽑아 도메인 JSON을 정본으로 내며 CSV로보기도 한다. CLI가 저장 없이 검사한다. ingest-spec은 외부 적재기가 읽는 매핑 계약이다.
12. **메타데이터와 그래프 인스턴스를 섞지 않는다.** 테넌트·온톨로지·스키마 스냅샷·매핑·버전 핀은 메타데이터 DB(1차 SQLite)에 둔다. 그래프 인스턴스는 각 그래프 DB에 둔다.
13. **메타데이터 접근은 저장소 trait다.** API·검증·MCP는 SQLite/PG 드라이버를 직접 보지 않는다. 이후 PostgreSQL은 같은 trait의 두 번째 백엔드다.
14. **정본 변경은 검증을 통과해야 한다.** 온톨로지 내용이 바뀌면 `ontology_version`을 올린다. 매핑 PUT은 테넌트 버전을 검증하고 같은 트랜잭션에서 스토어 핀을 갱신한다. 매핑 없는 스토어는 MCP 조회에서 제외한다. 핀이 불일치한 스토어가 질의에 등장한 타입을 저장된 매핑으로 호스팅하면 그 질의는 `ontology_version_mismatch`로 실패한다. 질의와 무관한 타입만 가진 불일치 스토어는 무시한다. 미매핑 스토어 타입은 에이전트 표면에 올리지 않는다. 다른 테넌트 때문에 프로세스 전체를 내리지 않는다.
15. **스킬은 정본을 직접 바꾸지 않는다.** MCP Resource로 현재 정본을 읽고 제안을 만든다. 반영은 사용자 승인 뒤 HTTP API로만 한다. 인스턴스 추출은 스킬이 아니며, CLI는 그래프 DB에 쓰지 않는다.
16. **벡터 DB는 검색 인덱스용 스토어다.** 적재는 loom 범위 밖이다. 벡터 스토어는 `search_entities`의 후보 `id_keys`만 고르고, 엔티티 본문은 그래프 스토어에서 기존 질의 경로로 읽는다. Cypher 실행 대상과 coverage 계산에서는 제외한다. 한 엔티티 타입은 테넌트 안에서 벡터 스토어 하나에만 매핑한다.

```mermaid
flowchart TB
  subgraph topDown [TopDown]
    DomainOnt["domain ontology"]
  end
  subgraph bottomUp [BottomUp]
    StoreA["store A schema"]
    StoreB["store B schema"]
  end
  Map["per-store mapping"]
  DomainOnt --> Map
  StoreA --> Map
  StoreB --> Map
  Map --> Backend["backend process"]
  Spa["React SPA"] -->|"HTTP /api"| Backend
  Skill["skills"] -->|"MCP Resource"| Backend
  Agent["agent"] -->|"MCP Tool"| Backend
  Backend --> Meta["metadata SQLite"]
  Backend -->|"pushdown"| Graphs["graph DB adapters"]
```

## 2. 컴포넌트와 경계

| 컴포넌트 | 책임 | 비책임 |
|----------|------|--------|
| `backend/` | 메타데이터 CRUD·검증, HTTP API, MCP Tool/Resource, Cypher 가드·플래너, 그래프 어댑터, ingest-spec 생성 | SPA 렌더, 스킬 추론, 인스턴스 추출, 그래프 인스턴스 정본 보관·적재 |
| `frontend/` | 테넌트·온톨로지·스토어·매핑 편집 UI | 질의 계획, 그래프 직접 접속, 인스턴스 추출 UI |
| `skills/` | 정형·비정형 원천에서 상향 후보·하향 제안·매핑 초안 | 정본 무단 반영, 인스턴스 추출, 그래프 DB 적재, DB 방언 산출 |
| `instance-extract/` | 테넌트 원문 로드·청크, 온톨로지 기반 추출, JSON/CSV 산출, CLI dry-run 검증 | 온톨로지 초안, 그래프 DB 적재, DB 방언 산출 |
| 메타데이터 DB | 테넌트·온톨로지·스키마·매핑·핀 | 그래프 인스턴스 |
| 그래프 DB | 스토어 인스턴스 | 도메인 온톨로지 정본 |

내부 설계: [backend/DESIGN.md](backend/DESIGN.md), [frontend/DESIGN.md](frontend/DESIGN.md), [skills/DESIGN.md](skills/DESIGN.md), [instance-extract/DESIGN.md](instance-extract/DESIGN.md).

## 3. 폴더 구조

현재. 별도 `mcp/` 폴더는 두지 않는다.

```
loom/
  AGENTS.md          CLAUDE.md, GEMINI.md → AGENTS.md
  ARCHITECTURE.md
  README.md
  ROADMAP.md
  backend/
    DESIGN.md
    Cargo.toml
    src/                 api, mcp, domain, persist, query, graph, events
    migrations/sqlite/
    tests/
  frontend/
    DESIGN.md
    package.json
    src/                 routes, components, api
  skills/
    DESIGN.md
    ontology-extract/
      SKILL.md
      scripts/
  instance-extract/
    DESIGN.md
    scripts/
  deploy/
    Dockerfile           backend + SPA 단일 이미지
    SETUP.md
    k8s/base/            OrbStack loom 네임스페이스
```

## 4. 메타데이터 형태

식별자는 문자열이다. 이름 규칙: entity `^[A-Z][A-Za-z0-9_]*$`, relationship `^[A-Z][A-Z0-9_]*$`, property `^[a-z][a-z0-9_]*$`. 테넌트·스토어 id는 `^[a-z][a-z0-9_]*$`.

속성 타입 1차: `string` | `int` | `float` | `bool` | `date` | `datetime`. `date`는 `YYYY-MM-DD`, `datetime`은 RFC 3339.

HTTP 문서에는 낙관적 잠금용 `revision`(정수)이 붙는다. YAML import/export와 MCP Resource 본문의 논리 문서에는 `revision`을 넣지 않는다.

### 4.1 Tenant

| 필드 | 설명 |
|------|------|
| `id` | 테넌트 id |
| `name` | 표시 이름 |
| `ontology_version` | 공통 온톨로지 버전 (semver 문자열) |
| `revision` | 테넌트·온톨로지 저장 세대. 생성 시 1 |

생성 직후 온톨로지는 빈 `entities`/`relationships`, 버전 `0.1.0`.

### 4.2 Domain ontology

논리 모델만 담는다. HTTP PUT·MCP Resource·YAML이 같은 문서다.

```json
{
  "ontology_version": "0.1.0",
  "entities": [
    {
      "name": "Person",
      "id_keys": ["ext_id"],
      "properties": [
        { "name": "ext_id", "type": "string", "required": true },
        { "name": "name", "type": "string", "required": false }
      ]
    },
    {
      "name": "Organization",
      "id_keys": ["ext_id"],
      "properties": [
        { "name": "ext_id", "type": "string", "required": true },
        { "name": "name", "type": "string", "required": false }
      ]
    }
  ],
  "relationships": [
    {
      "name": "WORKS_AT",
      "from": "Person",
      "to": "Organization",
      "properties": []
    }
  ]
}
```

불변:

- `id_keys` ⊆ `properties[].name`, 멤버는 `required: true`
- `relationships[].from` / `to` ∈ `entities[].name`
- 한 스토어 안에서 관계 인스턴스 식별은 `(type, from id_keys, to id_keys)`
- 이름 중복 불가
- 1차 제약: 관계 이름은 테넌트 안에서 유일하고 `from`/`to`는 단일 엔티티다. `Person -[:LOCATED_IN]-> City`와 `Organization -[:LOCATED_IN]-> City`를 같이 두지 못한다
- 1차 제약: 같은 두 노드 사이 같은 타입의 병렬 관계를 구분하지 않는다
- 내용이 바뀌면 `ontology_version`을 올린다. 같은 버전 문자열로 본문만 덮어쓰지 않는다

### 4.3 Store

| 필드 | 설명 |
|------|------|
| `id` | 스토어 id (테넌트 내 유일) |
| `tenant_id` | 소속 테넌트 |
| `kind` | 스토어 종류. 그래프 DB는 `neo4j` \| `memgraph` \| `puppygraph` \| `hydradb`. 벡터 검색 인덱스는 `pgvector` \| `qdrant`. 테스트·로컬 fixture는 `memory` |
| `ontology_version` | 스토어 핀. 매핑이 있으면 매핑·테넌트 버전과 같아야 조회에 쓰인다 |
| `connection` | 접속 정보. 라이브 kind는 필수, `memory`는 두지 않음. 응답은 `{ "url", "user"?, "secret_set" }` |
| `namespace` | 스토어가 쓰는 DB 안의 영역. `^[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}$`. `qdrant`는 필수, 다른 라이브 kind는 생략하면 DB 기본값, `memory`는 두지 않음 |
| `embedding` | 벡터 스토어(`pgvector`·`qdrant`)의 선택 임베딩 설정. 응답은 `{ "url", "model", "secret_set" }` |
| `revision` | 스토어 저장 세대 |

등록 시 `ontology_version`은 현재 테넌트 버전으로 핀한다. 온톨로지 버전을 바꿔도 스토어 핀은 자동으로 따라가지 않는다. 매핑이 있으면 `PUT .../mapping`이 핀을 같이 올린다. 매핑이 없을 때만 `PUT .../stores/{sid}`로 재핀한다.

`connection` 입력은 `{ "url", "user"?, "secret"? }`다. `url`에는 계정·비밀을 넣지 않는다. `secret`은 백엔드의 `LOOM_SECRET_KEY`로 암호화해 메타 DB에 두고, 키가 없으면 저장을 거부한다. 라이브 어댑터가 `connection`으로 접속하고 `namespace`로 영역을 고른다. 괄호는 선택이다.

| kind | `connection` | `namespace` | 비고 |
|------|--------------|-------------|------|
| `neo4j` | `url`, `user`, `secret` | 데이터베이스 | `neo4j://host:7687`. `secret`은 비밀번호 |
| `memgraph` | `url`, (`user`), (`secret`) | 데이터베이스 | `bolt://host:7687`. 기본은 인증 없음 |
| `puppygraph` | `url`, `user`, `secret` | 그래프 | `bolt://host:7687` |
| `hydradb` | `url`, `secret` | 그래프 id | 자체 운영 그래프 엔진. `bolt://host:7687`. `secret`은 토큰이고 Bolt 비밀번호 자리에 쓴다 |
| `pgvector` | `url`, `user`, (`secret`) | 스키마 | `postgresql://host:5432/db`. 매핑 `store_label`은 그 스키마의 테이블 |
| `qdrant` | `url`, (`secret`) | 컬렉션 | `http://host:6333`. `secret`은 API key |

그래프 kind의 `url` scheme은 `neo4j`·`bolt`와 각각의 `+s`·`+ssc`, `pgvector`는 `postgres`·`postgresql`, `qdrant`는 `http`·`https`다.

`PUT .../stores/{sid}/connection`은 `connection`과 `namespace`를 바꾼다. `id`·`kind`는 바꾸지 않는다. `secret`을 생략하면 기존 값을 유지하고, 빈 문자열이면 지운다. `url`이나 `user`가 바뀌면 기존 `secret`을 유지할 수 없다. `url`·`user`·`namespace`가 바뀌면 스키마 스냅샷을 지우고 매핑은 남긴다.

`embedding` 입력은 `{ "url", "model", "secret"? }`다. `url`은 OpenAI 호환 API의 기준 주소(`http://host:11434/v1`)이고 백엔드는 `<url>/embeddings`를 호출한다. `secret`은 Bearer 토큰이며 `connection.secret`과 같은 규칙으로 저장·유지·삭제한다. `PUT .../connection`에서 `embedding`을 생략하면 유지하고 `null`이면 지운다.

### 4.4 Store schema snapshot (상향)

introspect 또는 스킬 후보의 스냅샷. 스토어에서 **관측된** 이름을 담는다. 매핑의 의도 목록이 아니다.

```json
{
  "store_id": "store_a",
  "captured_at": "2026-12-27T00:00:00Z",
  "labels": [
    {
      "name": "Person",
      "properties": [{ "name": "ext_id", "types": ["string"] }],
      "key_candidates": ["ext_id"]
    }
  ],
  "relationship_types": [
    {
      "name": "WORKS_AT",
      "from_labels": ["Person"],
      "to_labels": ["Organization"],
      "properties": []
    }
  ]
}
```

### 4.5 Mapping

스토어마다 하나. 도메인 이름 ↔ 그 스토어 이름. 식별 키 대응은 `property_map`만 쓴다.

```json
{
  "store_id": "store_a",
  "ontology_version": "0.1.0",
  "entities": [
    {
      "name": "Person",
      "store_label": "Person",
      "property_map": { "ext_id": "ext_id", "name": "name" }
    }
  ],
  "relationships": [
    {
      "name": "WORKS_AT",
      "store_type": "WORKS_AT",
      "property_map": {}
    }
  ]
}
```

`qdrant` 매핑은 선택 `vector: { "type_field"?, "vector_name"? }`를 둔다. `type_field`가 있으면 그 payload 필드 값이 `store_label`인 포인트만 후보로 보고, 없으면 컬렉션 전체를 쓰며 엔티티는 하나만 매핑한다. `vector_name`은 이름 있는 벡터이고 없으면 기본 벡터다. `property_map` 값은 payload 필드다.

`pgvector` 매핑은 선택 `vector: { "vector_name"? }`를 둔다. `store_label`은 테이블이고 한 테이블에는 엔티티 하나만 매핑한다. `vector_name`은 벡터 컬럼이고, 없으면 테이블에 하나뿐인 `vector`·`halfvec` 컬럼을 쓴다. 거리 방식은 그 컬럼의 인덱스를 따르고 인덱스가 없으면 cosine이다. `property_map` 값은 컬럼이다.

불변 (오류):

- 매핑된 도메인 이름은 온톨로지에 있어야 한다
- 벡터 스토어 매핑에는 관계를 두지 않고, 같은 엔티티를 다른 벡터 스토어가 이미 매핑했으면 거부한다. `vector`는 벡터 스토어에만 두고, `type_field`는 `qdrant`에만 둔다
- 도메인 `id_keys`의 모든 키는 `property_map`에 있어야 한다
- `property_map` 키는 도메인 속성, 값은 스토어 속성이다
- `puppygraph` 엔티티의 스토어 속성 `id()`는 노드 ID 값이다. ID 컬럼이 속성으로 노출되지 않을 때 쓴다
- 관계 매핑이 있으면 양끝 entity도 같은 스토어에 매핑되어야 한다
- 매핑 `ontology_version`은 저장 시점의 테넌트 버전과 같아야 한다
- 읽기 매핑은 `id_keys`만 필수다. 그 외 속성은 빠져도 저장할 수 있다

경고 (저장은 허용):

- 스키마 스냅샷에 없는 `store_label` / `store_type` / 속성 / `from_labels`·`to_labels`
- 스냅샷이 없거나 비어 있거나, 기존 스토어에 아직 없는 타입을 추가 매핑하는 경우를 같은 규칙으로 다룬다

온톨로지의 모든 타입은 테넌트 안 최소 1개의 핀 일치·매핑된 스토어에 있어야 MCP가 그 타입을 연다. 이 조건은 `/validate`와 MCP Tool에서 검사한다. 매핑 PUT 자체는 부분 매핑을 허용한다.

## 5. HTTP API

SPA와 승인된 정본 반영이 사용한다. JSON. 오류는 `{ "error": "<code>", "message": "...", "issues": [ ... ] }`. `issues`는 검증 실패와 `/validate`에 넣는다.

```json
{
  "error": "validation_failed",
  "message": "2 validation issues",
  "issues": [
    {
      "code": "missing_id_key",
      "path": "entities[0].property_map.ext_id",
      "severity": "error",
      "message": "id_keys ext_id must be in property_map"
    }
  ]
}
```

`severity`는 `error` | `warning`. 경고만 있으면 저장은 성공하고, `/validate`는 `{ "ok": true, "issues": [ warning... ] }`를 줄 수 있다.

온톨로지 PUT, 이미 있는 매핑 PUT, 스토어 접속 PUT은 `If-Match: "<revision>"`을 요구한다. 없거나 다르면 412 `precondition_failed`. 매핑이 아직 없는 첫 PUT은 `If-Match`를 생략한다.

| 방법 | 경로 | 설명 |
|------|------|------|
| `GET` | `/api/tenants` | `{ "items": [ Tenant, ... ] }` |
| `POST` | `/api/tenants` | `{ "id", "name" }` → Tenant |
| `GET` | `/api/tenants/{tid}` | Tenant |
| `PUT` | `/api/tenants/{tid}` | `{ "name" }` |
| `DELETE` | `/api/tenants/{tid}` | 테넌트와 그 아래 스토어·스냅샷·매핑·온톨로지 삭제 |
| `GET` | `/api/tenants/{tid}/ontology` | §4.2 문서 + `revision` |
| `PUT` | `/api/tenants/{tid}/ontology` | §4.2 문서 전체. 검증 후 저장. 내용이 바뀌면 버전 bump. 테넌트 `ontology_version` 갱신. 스토어 핀은 그대로 |
| `GET` | `/api/tenants/{tid}/ontology.yaml` | YAML export. `Content-Type: application/yaml` |
| `PUT` | `/api/tenants/{tid}/ontology.yaml` | YAML import 후 검증·저장. `If-Match` 동일 |
| `GET` | `/api/tenants/{tid}/stores` | `{ "items": [ Store, ... ] }` |
| `POST` | `/api/tenants/{tid}/stores` | `{ "id", "kind", "connection"?, "namespace"?, "embedding"? }` |
| `GET` | `/api/tenants/{tid}/stores/{sid}` | Store |
| `PUT` | `/api/tenants/{tid}/stores/{sid}` | `{ "ontology_version" }` 재핀. 매핑이 있으면 409 |
| `PUT` | `/api/tenants/{tid}/stores/{sid}/connection` | `{ "connection", "namespace"?, "embedding"? }` 접속 수정. `If-Match`는 스토어 `revision` |
| `DELETE` | `/api/tenants/{tid}/stores/{sid}` | 스토어·스냅샷·매핑 삭제 |
| `POST` | `/api/tenants/{tid}/stores/{sid}/introspect` | 상향 스키마 갱신 후 스냅샷 반환 |
| `GET` | `/api/tenants/{tid}/stores/{sid}/schema` | §4.4. 없으면 404 |
| `GET` | `/api/tenants/{tid}/stores/{sid}/mapping` | §4.5. 없으면 404 |
| `PUT` | `/api/tenants/{tid}/stores/{sid}/mapping` | §4.5 전체. 테넌트 버전 검증 후 저장하고 스토어 핀을 같은 트랜잭션에서 갱신 |
| `DELETE` | `/api/tenants/{tid}/stores/{sid}/mapping` | 매핑만 삭제. 스토어는 조회 대상에서 빠진다 |
| `GET` | `/api/tenants/{tid}/stores/{sid}/ingest-spec` | §7 JSON. 매핑 없거나 핀 불일치면 409. 도메인 `required: true` 속성이 `property_map`에 없으면 409 |
| `POST` | `/api/tenants/{tid}/validate` | 현재 정본 검증. body가 있으면 `{ "ontology"?, "mappings"? }` 초안을 저장 없이 검증 |

HTTP 오류 코드: `not_found`, `validation_failed`, `conflict`, `ontology_version_mismatch`, `precondition_failed`, `store_unavailable`. 검증 실패는 400, 없음은 404, 핀·매핑·ingest 충돌은 409, revision 불일치는 412, 스토어 DB 접속·실행 실패는 502.

MCP 질의는 HTTP API에 두지 않는다. `/mcp`를 쓴다.

컨테이너 배포에서는 백엔드가 SPA 정적 파일을 같은 origin에서 서빙한다. `/api`와 `/mcp` 밖의 경로가 SPA다.

## 6. MCP

전송: Streamable HTTP, 경로 `/mcp`. `Host`는 `localhost`·`127.0.0.1`·`::1`과 `LOOM_MCP_ALLOWED_HOSTS`만 받는다. 프로세스·메타데이터는 HTTP API와 같다. 프로토콜은 MCP `2026-07-28` (세션 없는 POST, `subscriptions/listen`).

capability: `tools`, `resources.listChanged`. `notifications/resources/list_changed`는 Resource URI 목록이 바뀔 때만 낸다. 대상은 테넌트·스토어·스냅샷·매핑·스킬의 생성/삭제다. 온톨로지·매핑 본문만 바뀌면 목록이 그대로이므로 `list_changed`를 내지 않는다. 클라이언트는 본문을 다시 `resources/read`한다. 리소스 본문 구독(`subscribe`)은 1차에 두지 않는다.

### 6.1 Resource

| URI | 내용 | MIME |
|-----|------|------|
| `loom://tenants/{tid}/ontology` | 하향 온톨로지 JSON | `application/json` |
| `loom://tenants/{tid}/stores` | 스토어 목록·핀. `connection`·`embedding`은 뺀다 | `application/json` |
| `loom://tenants/{tid}/stores/{sid}/schema` | 상향 스키마 | `application/json` |
| `loom://tenants/{tid}/stores/{sid}/mapping` | 매핑 | `application/json` |
| `loom://tenants/{tid}/stores/{sid}/ingest-spec` | 외부 적재용 매핑 계약 | `application/json` |
| `loom://skills/{skill_id}` | `SKILL.md` 본문 | `text/markdown` |

`resources/list`, `resources/read`. URI 템플릿을 쓴다. 그래프 인스턴스 URI는 두지 않는다. 없는 테넌트·스토어·스킬은 리소스 없음 오류.

스냅샷·매핑 Resource는 해당 문서가 생긴 뒤에 목록에 오른다.

### 6.2 Tool

| 이름 | 입력 | 설명 |
|------|------|------|
| `list_entity_types` | `tenant_id` | 핀 일치·매핑된 엔티티. `name`, `id_keys`, `properties[{name,type,required}]`, `vector_search`(§6.6 `query` 검색 가능 여부) |
| `list_relationship_types` | `tenant_id` | 핀 일치·매핑된 관계. `name`, `from`, `to`, `properties[{name,type,required}]` |
| `search_entities` | `tenant_id`, `type`, `query?`, `filters?`, `limit?` | `type` 필수. 식별 키·허용 속성 exact 검색. `query`가 있으면 §6.6 벡터 검색. `filters`는 `{ "<property>": <value> }` AND. 기본 limit 50, 최대 100 |
| `run_cypher` | `tenant_id`, `query`, `params?` | 레벨 1 읽기 Cypher |

모두 읽기 전용. `tenant_id`가 가리키는 온톨로지 버전으로 가드한다. 클라이언트가 스토어를 고르지 않는다. 모르는 인자나 타입이 다른 인자는 `invalid_argument`다.

`search_entities`에서 `type`이 없으면 거부한다. 필터 속성이 온톨로지에 없으면 `ontology_guard_rejected`. 핀 일치 스토어 어디에도 그 속성이 매핑되어 있지 않으면 `coverage_miss`. 필터 값의 타입이 속성 타입과 다르면 `invalid_argument`다.

`run_cypher` 성공 본문: `{ "columns": ["..."], "rows": [ { ... } ] }`. 속성은 도메인 이름. `RETURN n`은 허용하고, 값은 매핑된 도메인 속성 객체다. 매핑되지 않은 스토어 속성은 넣지 않는다.

질의 경로:

1. 레벨 1 파서 → IR
2. 공통 온톨로지 가드. 온톨로지에 없는 이름은 `ontology_guard_rejected`
3. 매핑 없는 스토어는 제외. 핀 불일치 스토어가 질의 타입을 호스팅하면 `ontology_version_mismatch`
4. hop의 요청 속성을 매핑하지 않은 호스팅 스토어가 있으면 `coverage_miss`. 그 스토어만 빼고 조회하지 않음
5. 핀 일치 스토어가 해당 hop을 하나도 호스팅하지 않으면 `coverage_miss`
6. 스토어별 rewrite. 같은 스토어 연속 hop은 한 fragment
7. 스토어 경계에서 왼쪽 `id_keys` bind join
8. 중복 호스팅은 식별 키 merge. 한쪽이 null/없음이면 non-null을 취한다. 서로 다른 non-null은 실패
9. RETURN을 도메인 속성명으로 투영

### 6.3 Cypher 레벨 1

M7a 허용: `MATCH`, `WHERE`, `RETURN`, `DISTINCT`, `count(*)`, `count(x)`, 비교·`AND`/`NOT`, `$param`, `ORDER BY`, `SKIP`, `LIMIT`.

M7b 추가: `OPTIONAL MATCH`, `WITH`, 최소 `UNWIND`, `OR`, 단일 스토어에서 끝나는 가변 길이(최대 depth 3).

조회 편의 문법: `RETURN`의 `AS` 별칭, 괄호 조건, `IN`, `CONTAINS`, `STARTS WITH`, `ENDS WITH`, `IS [NOT] NULL`, 끝의 `;`. 이미 라벨을 준 변수는 다시 쓸 때 라벨을 생략할 수 있다. `count`와 다른 항목을 함께 반환하면 그 항목으로 묶어 센다. 질의에 쓴 `$param`이 `params`에 없으면 `invalid_argument`다.

집계 함수: `RETURN`에서 `min`, `max`, `sum`, `avg`, `collect`를 쓴다. 인자는 속성이나 변수이고 null은 빼고 계산하며, `count`와 같은 방식으로 묶는다. 값이 없으면 `sum`은 0, `collect`는 빈 목록, 나머지는 null이다. `sum`·`avg`에 숫자가 아닌 값이 오면 `invalid_argument`다. `count(DISTINCT x)`는 null을 뺀 서로 다른 값의 수이고, 노드는 `id_keys`로 구분한다. 관계 변수는 `count(DISTINCT)`에 쓸 수 없다.

거부: `CREATE`, `MERGE`, `SET`, `DELETE`, `REMOVE`, `CALL`, `UNION`, 파스 실패, 라벨 없는 노드, 타입 없는 관계, 온톨로지 밖 이름. 현재 공개 범위는 M7b다.

교차 스토어 규칙 (M7a·M7b 공통):

- 가변 길이가 스토어 경계를 넘으면 `unsupported_cypher`
- 서로 다른 스토어 변수에 걸친 `OR`는 `unsupported_cypher`
- `ORDER BY` / `SKIP` / `LIMIT`는 단일 스토어 단일 fragment일 때만 pushdown. 그 외는 merge 후 전역 적용
- `OPTIONAL MATCH`가 스토어 경계를 넘으면 left outer bind join (M7b)

기본 `LIMIT` 50, 최대 100. 백틱 식별자 없음. 사용자 파라미터 이름 `$store_id`는 허용한다. 내부 바인드만 `$__loom_` prefix를 쓴다.

### 6.4 Cypher 레벨 2

어댑터가 해당 마일스톤 절의 네이티브 지원을 선언한다. 미지원 절은 플래너가 나누거나 `unsupported_cypher`로 거절한다. `neo4j`·`memgraph`·`puppygraph`·`hydradb`는 라이브 어댑터로 introspect와 MCP 질의를 실행한다. 테스트 실행은 `memory` 어댑터를 쓴다.

### 6.5 오류 코드

| code | 의미 |
|------|------|
| `unsupported_cypher` | 해당 마일스톤 레벨 1 밖 또는 파스 실패 |
| `ontology_guard_rejected` | 온톨로지에 없는 이름 |
| `unguarded_raw_rejected` | 라벨·타입 없는 패턴 |
| `write_rejected` | 쓰기·프로시저 |
| `coverage_miss` | 온톨로지에는 있으나, 핀 일치 스토어가 hop을 호스팅하지 않거나 요청 속성을 매핑하지 않음 |
| `ontology_version_mismatch` | 질의 타입을 호스팅하는 스토어의 핀 불일치 |
| `intermediate_limit_exceeded` | 중간 행 상한 초과 |
| `reserved_param` | `$__loom_` 로 시작하는 파라미터 |
| `store_unavailable` | 스토어 DB나 임베딩 API 접속·실행 실패 또는 시간 초과 |
| `invalid_argument` | 모르는 Tool 인자, 타입이 다른 인자·필터 값, 빠진 `$param`, 숫자가 아닌 `sum`·`avg` 값 |
| `vector_search_unavailable` | `query` 검색에 쓸 벡터 스토어·어댑터·`embedding` 설정이 없음 |

MCP Tool 실패는 `isError: true`이고, 가능하면 HTTP와 같은 `error`/`message`/`issues`를 담는다.

### 6.6 벡터 검색

- 벡터 스토어는 스토어 kind `pgvector`·`qdrant`로 등록하고 `connection`·`namespace`와 `ontology_version` 핀을 같이 쓴다. 두 kind 모두 어댑터가 있다
- 임베딩 설정은 스토어의 `embedding`(§4.3), 매핑 형태는 §4.5를 따른다. 외부 적재기는 `ingest-spec`으로 이 계약을 읽는다
- `search_entities`의 `query`가 없거나 비어 있으면 기존 exact Cypher 경로를 쓴다
- `query`가 있으면 그 타입을 매핑한 벡터 스토어에서 후보 `id_keys`를 먼저 고르고, 그 후보와 `filters`로 그래프 스토어를 Cypher 조회한다. 결과는 유사도 순이다
- 벡터 스토어가 없거나 어댑터·`embedding`이 없으면 `vector_search_unavailable`, 핀이 다르면 `ontology_version_mismatch`다

## 7. ingest-spec

외부 적재기가 보는 매핑 계약. 온톨로지와 해당 스토어 매핑을 합친 JSON. 스토어에 `namespace`가 있으면 최상위에 넣는다. HTTP와 MCP Resource가 같은 문서를 준다. 읽기 부분 매핑과 달리, 이 계약은 도메인 `required: true` 속성이 모두 `property_map`에 있어야 한다. 벡터 스토어는 `id_keys`만 요구하고, 최상위에 `embedding_model`과 매핑의 `vector`를 넣는다. loom은 이 문서로 그래프 DB에 쓰지 않는다.

```json
{
  "tenant_id": "demo",
  "store_id": "store_a",
  "ontology_version": "0.1.0",
  "entities": [
    {
      "name": "Person",
      "id_keys": ["ext_id"],
      "properties": [
        { "name": "ext_id", "type": "string", "required": true },
        { "name": "name", "type": "string", "required": false }
      ],
      "store_label": "Person",
      "property_map": { "ext_id": "ext_id", "name": "name" }
    }
  ],
  "relationships": [
    {
      "name": "WORKS_AT",
      "from": "Person",
      "to": "Organization",
      "properties": [],
      "store_type": "WORKS_AT",
      "property_map": {}
    }
  ]
}
```

## 8. 인스턴스 추출

비정형 원천에서 현재 온톨로지에 맞는 인스턴스를 뽑는다. 구현 위치는 `instance-extract/` CLI다. CLI는 `tenant_id`로 원문 로더를 고른다. 기본 로더는 텍스트를 그대로 읽는다. `dart` 로더는 dart4 XML/ZIP을 표 행이 남은 텍스트로 바꾸고, 코드가 있는 칸은 규칙으로 인스턴스를 만든다. 그 텍스트를 청크로 나눈 뒤 현재 온톨로지를 제약으로 OpenAI 호환 chat completions를 호출한다. extract와 validate는 같은 로더를 쓴다. quote는 로더가 만든 텍스트의 substring이다. 백엔드 HTTP·MCP, SPA, `skills/`는 추출을 실행하지 않는다. Argo Workflows와 파일 선택 UI는 1차에 두지 않는다.

온톨로지는 로컬 YAML/JSON이거나, 실행 시 `GET /api/tenants/{tid}/ontology` 또는 저장한 MCP Resource 스냅샷이다. 모델 접속은 `LOOM_LLM_BASE_URL`, `LOOM_LLM_API_KEY`, `LOOM_LLM_MODEL`이다. 산출 이름은 도메인 이름이다. 스토어 라벨·Cypher·DB 방언은 넣지 않는다.

JSON이 정본이다. CSV는 같은 내용의 내보내기다. 엔티티와 관계를 파일로 나눈다.

```json
{
  "tenant_id": "demo",
  "ontology_version": "0.1.0",
  "entities": [
    {
      "type": "Person",
      "id_keys": { "ext_id": "p1" },
      "properties": { "ext_id": "p1", "name": "Ada" },
      "evidence": [{ "source": "note.txt", "quote": "Ada works at Acme" }]
    }
  ],
  "relationships": [
    {
      "type": "WORKS_AT",
      "from": { "type": "Person", "id_keys": { "ext_id": "p1" } },
      "to": { "type": "Organization", "id_keys": { "ext_id": "o1" } },
      "properties": {},
      "evidence": [{ "source": "note.txt", "quote": "Ada works at Acme" }]
    }
  ]
}
```

CLI dry-run 검증. 그래프·메타데이터에 쓰지 않는다. 백엔드 `/validate`는 이 문서를 받지 않는다.

거부: 온톨로지에 없는 타입, `id_keys` 누락, 관계 끝점 타입 불일치, `required` 속성 누락, 산출 `ontology_version`과 검사에 쓴 온톨로지 버전 불일치. 비정형 값의 `quote`가 로더 텍스트 substring이 아니면 그 행을 버린다. 식별자는 모델이 만들지 않고 원천 키 또는 규칙으로 붙인다. dart XML/ZIP을 검사할 때는 `--tenant dart`를 준다.

실패하면 종료 코드와 `issues[]`를 남긴다. `issues` 형태는 §5와 같다.

## 9. 파일럿 온톨로지

첫 검증 세트: entity `Person`·`Organization` (`id_keys: [ext_id]`, 속성 `ext_id`·`name`), relationship `WORKS_AT` (`Person`→`Organization`).
