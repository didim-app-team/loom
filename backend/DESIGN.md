# backend — DESIGN

백엔드 **내부** 설계. 컴포넌트 간 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md).

## Commands

```bash
cd backend
cargo test
cargo run
```

기본 listen은 `127.0.0.1:8080`. `LOOM_LISTEN`, `LOOM_METADATA_URL`(기본 `sqlite:loom.db`), `LOOM_SKILLS_DIR`(기본 `../skills`)로 바꾼다. 스토어 비밀을 저장하려면 `LOOM_SECRET_KEY`에 64자리 hex(32바이트)를 준다. MCP는 `/mcp`. `LOOM_STATIC_DIR`을 주면 그 디렉터리의 SPA 빌드를 서빙한다. `/mcp`는 기본으로 `Host`가 `localhost`·`127.0.0.1`·`::1`인 요청만 받고, `LOOM_MCP_ALLOWED_HOSTS`에 쉼표로 구분한 호스트를 더 허용한다.

Neo4j·Memgraph·PuppyGraph·HydraDB 통합 테스트는 아래처럼 띄운 DB가 있을 때만 돈다. Neo4j·Memgraph·HydraDB 테스트는 그 DB의 데이터를 지운다.

```bash
docker run -d --name loom-neo4j-test -p 127.0.0.1:17687:7687 -e NEO4J_AUTH=neo4j/loomtest123 neo4j:5-community
docker run -d --name loom-memgraph-test -p 127.0.0.1:17688:7687 -e MEMGRAPH_USER=memgraph -e MEMGRAPH_PASSWORD=loomtest123 memgraph/memgraph
tests/fixtures/puppygraph.sh up
tests/fixtures/hydradb.sh up
LOOM_TEST_NEO4J_URL=bolt://127.0.0.1:17687 LOOM_TEST_MEMGRAPH_URL=bolt://127.0.0.1:17688 LOOM_TEST_PUPPYGRAPH_URL=bolt://127.0.0.1:17690 LOOM_TEST_HYDRADB_URL=bolt://127.0.0.1:17691 cargo test --test neo4j_live
tests/fixtures/puppygraph.sh down
tests/fixtures/hydradb.sh down
```

Qdrant 통합 테스트는 아래 DB가 있을 때만 돈다. 임베딩 API는 테스트 안의 가짜 서버를 쓴다.

```bash
docker run -d --name loom-qdrant-test -p 127.0.0.1:16333:6333 -e QDRANT__SERVICE__API_KEY=loomtest123 qdrant/qdrant
LOOM_TEST_QDRANT_URL=http://127.0.0.1:16333 cargo test --test qdrant_live
```

pgvector 통합 테스트도 아래 DB가 있을 때만 돈다.

```bash
docker run -d --name loom-pgvector-test -p 127.0.0.1:15432:5432 -e POSTGRES_PASSWORD=loomtest123 pgvector/pgvector:pg17
LOOM_TEST_PGVECTOR_URL=postgresql://127.0.0.1:15432/postgres cargo test --test pgvector_live
```

## 역할

단일 프로세스에서 HTTP API와 MCP(`/mcp`)를 연다. 메타데이터 DB와 그래프 어댑터를 두 표면이 공유한다. 인스턴스 추출과 그래프 DB 적재는 하지 않는다. `/validate`는 온톨로지·매핑 초안만 검사한다.

## 예정 모듈

1차는 단일 crate. 모듈 경계는 유지하고, MCP를 나중에 떼기 쉽게 `api`/`mcp`를 분리한다. 의존 방향은 아래로만 향한다.

```
backend/
  Cargo.toml
  src/
    main.rs         listen, migrate, /api + /mcp
    api/            HTTP 핸들러, If-Match, 오류 본문
    mcp/            rmcp. Resource + Tool, listen 전달
    domain/         타입, 검증, ingest-spec 생성
    persist/        저장소 trait + sqlite 구현
    query/          파서, 가드, 플래너, 실행기, search
    graph/          GraphAdapter trait + memory·neo4j·memgraph·puppygraph·hydradb·qdrant·pgvector 구현
    events/         URI 목록 변경 broadcast
  migrations/sqlite/
  tests/
```

`api`와 `mcp`는 `domain`·`persist`·`query`만 호출한다. SQL과 그래프 방언은 `persist`·`graph` 안에 둔다.

HTTP 프레임워크는 axum, MCP는 rmcp `StreamableHttpService`를 `/mcp`에 붙인다. 공유 상태(풀, 어댑터, 이벤트)는 `Clone` 핸들로 넘긴다.

`LOOM_STATIC_DIR`이 있으면 `api::with_static_dir`가 라우터에 정적 서빙을 붙인다. 없는 경로는 `index.html`로 돌려 SPA 라우팅을 살리고, 없는 `/api/*`는 404로 둔다.

## persist

trait:

- `TenantRepo`
- `OntologyRepo`
- `StoreRepo`
- `MappingRepo`

1차 구현은 sqlx `SqlitePool`. 이후 `PgPool` 구현을 같은 trait에 추가한다. `sqlx::AnyPool`은 쓰지 않는다. 각 백엔드 구현 모듈이 trait 메서드의 자체 SQL을 소유한다. SQLite는 `?`, PostgreSQL은 `$1`을 쓴다.

마이그레이션: `migrations/sqlite/`. PG를 넣을 때 `migrations/postgres/`를 추가한다. 연결 문자열로 백엔드를 고른다. 기본은 SQLite 파일.

SQLite: `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, `busy_timeout = 5000`. 테스트는 `sqlite::memory:`. REST 쓰기와 MCP 읽기가 같은 프로세스에서 겹친다.

테이블 초안:

| 테이블 | 키 | 내용 |
|--------|----|------|
| `tenants` | `id` | name, ontology_version, revision |
| `ontologies` | `tenant_id` | ontology_version, payload_json, revision |
| `stores` | `(tenant_id, id)` | kind, ontology_version, connection_url, connection_user, connection_secret, namespace, embedding_url, embedding_model, embedding_secret, revision |
| `store_schema_snapshots` | `(tenant_id, store_id)` | payload_json, captured_at |
| `mappings` | `(tenant_id, store_id)` | ontology_version, payload_json, revision |

`ontologies`·`stores`·`mappings`는 `tenants`를 참조한다. 스냅샷·매핑은 해당 스토어를 참조한다. 테넌트 삭제와 스토어 삭제는 cascade. 연결할 때 `stores.namespace`가 없으면 `002_store_namespace.sql`, `connection_url`이 없으면 `003_store_connection.sql`, `embedding_url`이 없으면 `004_store_embedding.sql`을 적용한다. 003은 `dsn_env` 컬럼을 지운다.

`connection_secret`은 AES-256-GCM 암호문이다. nonce는 매번 새로 만들고, AAD는 `tenant_id/store_id`다. `embedding_secret`도 같은 방식이고 AAD는 `tenant_id/store_id/embedding`이다. 암호화는 `persist/secret.rs`가 맡고 `Store`에는 `secret_set`만 싣는다.

온톨로지는 문서 한 행이다. 다형 property 테이블과 버전 이력 테이블은 1차에 없다. `payload_json`은 ARCHITECTURE §4 논리 문서다. `revision`은 컬럼에만 두고 JSON 정본에는 넣지 않는다.

저장 규칙:

- 생성 시 `revision = 1`. 성공한 PUT마다 해당 문서 `revision`을 1 올린다
- 온톨로지 PUT: `If-Match`가 `ontologies.revision`과 같을 때만, 한 트랜잭션에서 `ontologies`와 `tenants.ontology_version`/`tenants.revision`을 갱신한다. 스토어 핀은 바꾸지 않는다
- 매핑 PUT: `If-Match`가 기존 매핑 `revision`과 같을 때만. 첫 저장은 매핑이 없으므로 `If-Match`를 요구하지 않고 `revision = 1`로 만든다. 같은 트랜잭션에서 `stores.ontology_version`을 테넌트 버전으로 올리고 `stores.revision`도 올린다
- 스토어 재핀 PUT: 매핑이 없을 때만. `stores.revision`을 올린다
- 스토어 접속 PUT: `If-Match`가 `stores.revision`과 같을 때만. 한 트랜잭션에서 접속 정보를 바꾸고 필요하면 스냅샷을 지우며 `stores.revision`을 올린다
- YAML PUT의 `If-Match`는 온톨로지 PUT과 같다

## domain 검증

저장 전 검사. `severity: error`가 있으면 DB를 바꾸지 않는다. `warning`만 있으면 저장하고 응답 `issues`에 남긴다.

오류 코드 초안:

| code | 대상 |
|------|------|
| `invalid_name` | 이름 정규식 |
| `duplicate_name` | 엔티티·관계·속성 중복 |
| `missing_id_key` | `id_keys`가 속성에 없거나 `property_map`에 없음 |
| `id_key_not_required` | `id_keys` 멤버가 `required: false` |
| `unknown_endpoint` | 관계 `from`/`to`가 엔티티에 없음 |
| `version_not_bumped` | 본문이 바뀌었는데 `ontology_version`이 같음 |
| `invalid_connection` | `connection` 누락, `url` scheme·형식 오류, kind별 `user`·`secret` 규칙 위반, `memory`에 지정 |
| `invalid_namespace` | `namespace` 형식 오류, `qdrant`에서 누락, `memory`에 지정 |
| `invalid_embedding` | 벡터 스토어 밖의 `embedding`, `url`·`model` 오류 |
| `invalid_vector_mapping` | 벡터 스토어의 관계 매핑, 엔티티 중복 호스팅, `qdrant`에서 `type_field` 없이 엔티티 여럿, `pgvector`의 `type_field`·테이블 중복, 벡터 스토어 밖의 `vector` |
| `unknown_domain_name` | 매핑 이름이 온톨로지에 없음 |
| `unmapped_endpoint` | 관계 매핑의 양끝 엔티티가 같은 스토어에 없음 |
| `mapping_version_mismatch` | 매핑 `ontology_version` ≠ 테넌트 버전 |
| `invalid_property_type` | 허용 타입 밖, `date`/`datetime` 형식 오류 |
| `snapshot_name_missing` | warning. 스냅샷에 스토어 라벨·타입·속성·끝점이 없음 |

본문 변경 여부는 현재 문서와 요청 문서에서 `ontology_version`을 제외하고 비교한다. 같으면 버전을 유지해도 된다. 다르면 버전 bump가 필수다.

관계 이름 유일, 단일 `from`/`to`, 병렬 관계 비구분은 ARCHITECTURE §4.2 1차 제약으로 검사한다.

`POST /validate`:

- body가 없으면 현재 온톨로지·모든 매핑·핀을 검사한다
- body에 `ontology`가 있으면 그 초안으로 검사하고 저장하지 않는다
- body에 `mappings`가 있으면 `{ store_id, mapping }` 목록으로 해당 스토어만 초안 매핑을 쓴다
- MCP가 타입을 열려면 온톨로지의 모든 타입이 핀 일치·매핑 스토어에 최소 1회 있어야 한다. 이 실패는 `/validate`와 MCP Tool에서 `error`다. 매핑 PUT 자체는 부분 매핑을 허용한다

ingest-spec 생성:

1. 스토어 핀 == 테넌트 버전, 매핑 존재
2. 매핑된 각 엔티티·관계에 대해 온톨로지 속성 정의를 붙인다
3. 도메인 `required: true` 속성이 `property_map`에 없으면 409. 벡터 스토어는 `id_keys`만 본다
4. 관계에는 `from`/`to`/`properties`를 온톨로지에서 복사한다

## graph

```text
trait GraphAdapter {
  kind() -> StoreKind
  capabilities() -> CypherCaps
  introspect() -> StoreSchema
  query(fragment: StoreFragment, params: Map) -> Rows
}

CypherCaps {
  match, where, ret, distinct, count,
  order, skip, limit, param,
  optional_match, with, unwind, or, var_length,
  unwind_bind_rows
}
```

- 테스트 기본: `memory` 어댑터. fixture로 노드·관계를 넣고 introspect가 라벨·타입을 모은다
- HTTP kind는 `neo4j`·`memgraph`·`puppygraph`·`hydradb`·`pgvector`·`qdrant`·`memory`다. 라이브 kind는 `connection`이 필요하다. `neo4j`·`memgraph`·`puppygraph`·`hydradb`는 라이브 어댑터를 쓰고, `qdrant`·`pgvector`는 벡터 어댑터를 쓴다. 테스트 실행은 `memory`를 쓴다
- 벡터 kind `pgvector`·`qdrant`는 `select_stores`, `mapped_props`, MCP 타입 목록, `validate_coverage`에서 뺀다
- `capabilities`가 레벨 2다. 해당 마일스톤 절을 못 돌리면 그 필드를 false로 둔다
- `unwind_bind_rows`를 쓸 수 없는 `hydradb`는 bind 값을 `IN` 목록으로 내리고 결과를 어댑터에서 입력 행과 맞춘다

`StoreFragment`는 스토어 이름(라벨·관계 타입·속성)으로 rewrite된 읽기 질의다. 도메인 이름은 fragment에 남기지 않는다.

접속 정보는 `stores`의 `connection_*` 컬럼에서 읽는다. kind별 필드는 [ARCHITECTURE.md](../ARCHITECTURE.md) §4.3. `memory`는 프로세스 안 fixture이며 `connection`이 없다.

### neo4j·memgraph·puppygraph·hydradb

- `neo4rs` 0.9 Bolt 드라이버. `namespace`가 있으면 그 데이터베이스를, 없으면 서버 기본 데이터베이스를 쓴다. `memgraph`는 계정 없이도 접속한다
- 접속 풀은 테넌트·스토어별로 캐시하고, 접속 정보나 `namespace`가 바뀌면 새로 만든다
- 실행은 트랜잭션에서 읽고 rollback한다. 한 번의 제한 시간은 15초. 접속·실행 실패와 시간 초과는 `store_unavailable`이고 상세는 서버 로그에만 남긴다
- 스토어 식별자는 백틱으로 감싼다. 값은 모두 파라미터로 넘긴다. 어댑터는 읽기 질의만 만든다
- 반환 값의 date·datetime은 ISO 8601 문자열로 바꾼다
- introspect는 `db.labels`·`db.relationshipTypes`로 이름을 모으고, 이름마다 최대 100개 표본에서 속성과 관계 끝점을 관측한다. 유일 제약은 `key_candidates`에 넣는다
- `memgraph` introspect는 노드와 관계를 훑어 라벨·타입을 모으고, `SHOW CONSTRAINT INFO`의 `unique` 제약을 `key_candidates`에 넣는다
- `puppygraph` introspect는 `db.schema.*` 프로시저로 스키마를 읽고, 엔티티마다 `id()`를 속성과 `key_candidates`에 넣는다
- `puppygraph`의 `id()`는 `Label[value]`에서 `value`만 꺼내고, 도메인 타입이 `int`·`float`면 숫자로 바꾼다. 필터는 동등 비교만 내리고 `id(n)`과 비교한다
- `hydradb`는 Bolt 5만 받으므로 `neo4j` 0.2 드라이버를 blocking 스레드에서 쓴다. 사용자명은 `neo4j`, 비밀번호는 `secret` 토큰이고 auto-commit 읽기로 실행한다. 기본 엔진 `experimental`을 기준으로 한다
- `hydradb` fragment는 `UNWIND` 없이 `MATCH`로 시작한다. 입력 행 bind는 속성마다 `IN` 목록으로 내리고, 돌려받은 bind 값으로 입력 행과 맞춘다. 복합 bind에서 후보가 상한을 채우면 입력 행 묶음마다 다시 조회한다. 가변 길이 관계는 관계 목록을 받아 매핑된 속성만 남긴다
- `hydradb` introspect는 노드와 관계를 훑어 라벨·타입을 모으고, 노드 upsert 키 `id`를 `key_candidates`에 넣는다

### qdrant

- REST API를 `reqwest`로 호출한다. `secret`은 `api-key` 헤더로 보내고 제한 시간은 15초다. 실패는 `store_unavailable`
- introspect는 컬렉션 정보를 확인하고 포인트 최대 100개의 payload 필드를 관측한다. 저장된 매핑에 `vector.type_field`가 있으면 그 값마다 라벨을 나누고, 없으면 컬렉션 이름 하나로 둔다
- 임베딩은 `<embedding.url>/embeddings`에 `{ model, input }`을 보내 `data[0].embedding`을 받는다
- 후보 검색은 `POST /collections/{namespace}/points/query`에 벡터, `using`, `type_field` 필터, `id_keys` payload만 요청한다

### pgvector

- `sqlx` PostgreSQL로 요청마다 접속하고 읽기 전용 트랜잭션에서 실행한다. 제한 시간은 15초다. 실패는 `store_unavailable`
- 스키마는 `namespace`이고 없으면 접속의 `current_schema()`다
- introspect는 `vector` 확장을 확인하고 스키마의 테이블·뷰를 라벨로, 컬럼을 속성으로, 기본 키를 `key_candidates`로 둔다
- 임베딩은 `qdrant`와 같은 호출을 쓴다
- 후보 검색은 벡터 컬럼과 질의 벡터의 거리 순으로 `id_keys` 컬럼을 읽는다. 거리 연산자는 그 컬럼의 HNSW·IVFFlat 인덱스 연산자 클래스에서 고르고, 없으면 cosine이다. 인덱스가 후보 수보다 적게 돌려주지 않도록 `hnsw.ef_search`를 후보 수에 맞춘다

## query

요청 속성 수집: 한 hop(엔티티 또는 관계)에서 `WHERE`·`RETURN`·`ORDER BY`·`DISTINCT`·`count(x)`·`search_entities.filters`가 가리키는 도메인 속성 전부. `RETURN n`과 `count(n)`은 그 타입에서 **어느 핀 일치 스토어든 매핑한 속성**을 요청으로 본다. 한 호스팅 스토어가 그중 하나라도 빠지면 `coverage_miss`다.

M7a EBNF 부분집합:

```text
Query      := Match Where? Return
Match      := 'MATCH' Pattern (',' Pattern)*
Pattern    := Node (Rel Node)*
Node       := '(' Ident ':' Label ('{' PropMap '}')? ')'
Rel        := '-' '[' Ident? ':' RelType ']' ('->' | '-')
              | '<-' '[' Ident? ':' RelType ']' '-'
Where      := 'WHERE' Expr
Expr       := AndExpr
AndExpr    := NotExpr ('AND' NotExpr)*
NotExpr    := 'NOT'? Cmp
Cmp        := Value ( '=' | '<>' | '<' | '<=' | '>' | '>=' ) Value
Value      := Ident '.' Prop | Param | Literal
Return     := 'RETURN' 'DISTINCT'? Item (',' Item)* Order? Skip? Limit?
Item       := Ident | Ident '.' Prop | Count
Count      := 'count' '(' ( '*' | Ident | Ident '.' Prop ) ')'
Order      := 'ORDER' 'BY' Item ('ASC' | 'DESC')?
Skip       := 'SKIP' Integer
Limit      := 'LIMIT' Integer
Param      := '$' Ident
```

M7b는 `OPTIONAL MATCH`, `WITH`, `UNWIND`, `OR`, `-[r:T*1..3]->`를 추가한다. 파서는 외부 크레이트 없이 아래 부분집합만 읽는다.

```text
Query      := Clause+ Return
Clause     := Unwind | Match | Optional | With
Unwind     := 'UNWIND' (Param | List) 'AS' Ident
Match      := 'MATCH' Pattern (',' Pattern)* Where?
Optional   := 'OPTIONAL' 'MATCH' Pattern (',' Pattern)* Where?
With       := 'WITH' WithItem (',' WithItem)* Where?
WithItem   := Item ('AS' Ident)?
Expr       := OrExpr
OrExpr     := AndExpr ('OR' AndExpr)*
Rel        := M7a Rel | '-' '[' Ident? ':' RelType VarLen ']' ('->' | '-')
              | '<-' '[' Ident? ':' RelType VarLen ']' '-'
VarLen     := '*' Integer? ('..' Integer?)?
List       := '[' (Value (',' Value)*)? ']'
```

조회 편의 문법의 `IN`·`CONTAINS`·`STARTS WITH`·`ENDS WITH`·`IS [NOT] NULL`은 `Cmp` 연산으로 두고 실행기가 평가한다. 라벨을 생략한 변수는 파서가 앞선 라벨로 채우고, `WITH` 뒤에는 넘긴 변수만 이어진다. 쓰기 키워드 검사는 문자열 리터럴을 빼고 한다. `RETURN` 별칭은 결과 컬럼 이름이 되고 `ORDER BY`에서 쓸 수 있다. `count`가 여럿이면 컬럼 이름은 `count(p)`처럼 인자를 붙인다.

`min`·`max`·`sum`·`avg`·`collect`·`count(DISTINCT)`는 `count`와 같은 그룹에서 계산한다. 컬럼 이름은 `max(p.age)`, `count(DISTINCT p)`처럼 함수와 인자를 쓴다. `min`·`max`는 `ORDER BY`와 같은 순서로 비교한다. `WITH` 안의 집계는 `unsupported_cypher`다.

가변 길이 `*` 또는 상한 생략은 최대 3으로 본다. 상한이 3을 넘으면 `unsupported_cypher`. `OPTIONAL MATCH`의 `WHERE`는 그 패턴의 일부다. `UNWIND` 입력이 null이거나 빈 목록이면 그 행을 버린다.

실행:

1. 해당 마일스톤 파서 → IR. 실패·쓰기·무라벨은 각각 `unsupported_cypher` / `write_rejected` / `unguarded_raw_rejected`
2. 온톨로지 가드. 없는 타입·관계·속성은 `ontology_guard_rejected`
3. 스토어 선택
   - 매핑 없는 스토어 제외
   - 핀 ≠ 테넌트 버전이고, 저장된 매핑이 질의 타입(엔티티 또는 관계)을 하나라도 가지면 `ontology_version_mismatch`
   - 핀 불일치여도 질의 타입을 호스팅하지 않으면 무시
4. 핀 일치·매핑 스토어 중 hop을 호스팅하는 집합을 구한다. 비면 `coverage_miss`
5. 그 집합의 어떤 스토어든 요청 속성을 `property_map`에 빠뜨리면 `coverage_miss`. 그 스토어만 빼고 조회하지 않는다
6. 플래너: 같은 스토어 연속 hop은 한 fragment. 스토어가 바뀌는 경계에서 자른다
7. `ORDER BY`/`SKIP`/`LIMIT`/`DISTINCT`/`count`는 단일 스토어 단일 fragment일 때만 pushdown. 그 외는 merge 후 전역 적용
8. fragment를 스토어 이름으로 rewrite해 어댑터 실행
9. 경계: 왼쪽 행의 도메인 `id_keys`를 `$__loom_keys` 또는 `$__loom_rows`로 bind하고 hash join
10. 중복 호스팅: 같은 타입·같은 `id_keys`면 한 행으로 합친다. 속성 값이 null/없음이면 non-null을 취한다. 서로 다른 non-null이면 실패하고 부분 결과를 주지 않는다
11. RETURN을 도메인 속성명으로 투영. `RETURN n`은 매핑된 도메인 속성 객체. 스토어 전용 속성은 넣지 않는다

`search_entities`: `type` 필수. 필터 속성이 온톨로지에 없으면 `ontology_guard_rejected`. 요청 속성 수집 규칙은 `run_cypher`와 같다. 기본 limit 50, 최대 100.

`query`가 있으면 그래프 쪽 가드와 coverage를 먼저 확인하고 벡터 후보를 고른다. 후보 수는 `limit`이고 `filters`가 있으면 `limit`의 10배(최대 1000)다. 후보 `id_keys`를 입력 행으로 넣어 그래프를 조회한 뒤 유사도 순으로 정렬해 `limit`만큼 돌려준다. 그래프에 없는 후보는 뺀다.

`list_entity_types` / `list_relationship_types`: 핀 일치·매핑된 스토어에 한 번이라도 나온 타입만, 온톨로지 스키마를 반환한다. `vector_search`는 그 타입을 매핑한 핀 일치 벡터 스토어에 `embedding`이 있을 때 `true`다. Tool 설명에는 입력 뜻과 지원 Cypher 문법을 적는다.

중간 행 상한 기본 10_000. 초과 시 `intermediate_limit_exceeded`. 라이브 fragment가 상한을 넘겨 돌려주면 실행기에서 거르기 전에 실패한다.

실행기는 비동기다. 절 순서, `OPTIONAL MATCH`, `WITH`, `UNWIND`, 최종 `WHERE`와 투영은 실행기가 맡고, 패턴 매칭만 스토어별로 나눈다.

- `memory`는 fixture를 직접 훑는다
- `neo4j`·`memgraph`·`puppygraph`는 패턴 하나를 Cypher fragment 하나로 보낸다. 입력 행은 `UNWIND $__loom_rows`로 넘기고, 이미 바인드된 노드는 `id_keys`로 맞춘다. fragment는 매핑된 속성만 돌려준다
- `hydradb`도 같은 fragment를 쓰지만 입력 행 값과의 비교는 동등 비교만 내린다
- 인라인 속성과 `AND`로 묶인 `속성 비교 상수` 조건은 fragment의 `WHERE`로 내린다. `IN`은 상수 목록, `CONTAINS`·`STARTS WITH`·`ENDS WITH`는 문자열 상수, `IS [NOT] NULL`은 모든 속성 타입에서 내린다
- `OR`·`NOT`은 안의 조건이 모두 상수 비교일 때 통째로 내린다. `<>`와 `NOT`은 실행기와 같이 null 속성을 참으로 보도록 `IS NULL OR ...`로 바꾼다
- date 비교는 `YYYY-MM-DD` 상수일 때 `date($p)`와 `$p` 두 형태를 `OR`로 묶어 내린다. 스토어가 날짜를 date나 문자열 어느 쪽으로 저장해도 맞는다. date `IN`은 동등 비교의 `OR`로 푼다. datetime 비교는 실행기가 평가한다
- 절 하나·패턴 하나·스토어 하나이고 `WHERE`를 모두 내렸으면 `SKIP`+`LIMIT`를 fragment에 내린다. `ORDER BY`가 datetime이 아닌 속성이면 정렬도 함께 내린다. `DISTINCT`나 집계가 있으면 내리지 않는다
- 같은 조건에서 집계가 있으면 그룹 집계를 fragment에 내린다. 묶는 항목은 속성, 집계는 `count`·`count(DISTINCT)`·`min`·`max`와 숫자 속성의 `sum`·`avg`다. `collect`와 datetime 속성은 실행기가 계산한다. 그룹 수가 중간 행 상한을 넘으면 실패하고, 정렬과 `SKIP`·`LIMIT`는 실행기가 적용한다
- date·datetime `id_keys`로 이미 바인드된 노드를 잇는 질의는 `unsupported_cypher`
- 문자열끼리의 대소 비교는 사전순이고, RFC 3339 시각끼리는 시각으로 비교한다. `ORDER BY`는 값을 타입대로 정렬하며 `RETURN`에 없는 속성으로도 정렬한다

교차 스토어 가변 길이, 교차 스토어 `OR`는 M7b에서도 `unsupported_cypher`. M7b `OPTIONAL MATCH` 교차 경계는 left outer bind join. 오른쪽이 없으면 오른쪽 변수는 null이다.

## api

핸들러는 얇게 둔다. 경로는 ARCHITECTURE §5.

| 상황 | HTTP | code |
|------|------|------|
| 검증 error | 400 | `validation_failed` |
| 없음 | 404 | `not_found` |
| 매핑 있는 스토어 재핀, ingest 불가, 버전 충돌 | 409 | `conflict` 또는 `ontology_version_mismatch` |
| `If-Match` 없음/불일치 | 412 | `precondition_failed` |
| 스토어 DB 접속·실행 실패 | 502 | `store_unavailable` |

성공한 매핑 PUT 응답에는 저장된 mapping과 갱신된 store 핀을 같이 줄 수 있다. SPA가 스토어 Query를 무효화하면 된다.

YAML import는 파싱 → domain 검증 → 저장. export는 현재 정본을 YAML로 직렬화한다. JSON과 YAML은 같은 필드 이름이다. YAML에는 `revision`을 넣지 않는다. GET ontology JSON에는 `revision`을 붙인다.

## mcp

`rmcp` Streamable HTTP를 axum `/mcp`에 붙인다. Resource 읽기는 persist, Tool 질의는 query 모듈.

테넌트 컨텍스트는 Tool 인자의 `tenant_id` 또는 Resource URI path다. 스토어를 클라이언트가 고르지 않는다.

`resources/list` 구성:

- 모든 테넌트에 대해 ontology, stores URI
- 스냅샷이 있는 스토어만 schema URI
- 매핑이 있는 스토어만 mapping, ingest-spec URI
- `LOOM_SKILLS_DIR/<skill_id>/SKILL.md`가 있는 스킬만 skill URI

기본 `LOOM_SKILLS_DIR`는 저장소 `skills/`.

`resources/read`는 persist 또는 스킬 파일을 읽어 ARCHITECTURE §6.1 MIME으로 반환한다. 논리 JSON에는 `revision`을 넣지 않는다.

저장 성공 시 `events`로 알린다.

| 사건 | list_changed |
|------|----------------|
| 테넌트·스토어 생성/삭제 | 예 |
| 스냅샷 최초 생성, 매핑 최초 생성/삭제 | 예 |
| 스킬 파일 추가/삭제 | 예. 1차는 기동 시 목록이 고정이면 생략 가능 |
| 온톨로지 본문 수정, 매핑 본문 수정, 재 introspect | 아니오 |

mcp 모듈은 `subscriptions/listen`에서 `resourcesListChanged`를 수락한 스트림에만 `notifications/resources/list_changed`를 보낸다. broadcast 수신 루프는 listen 핸들러가 가진다.

Tool 실패는 `isError: true`이고 `{ error, message, issues? }`를 텍스트/JSON으로 담는다.

## 프로세스

한 바이너리. 설정: listen 주소, 메타데이터 URL, `LOOM_SKILLS_DIR`, `LOOM_SECRET_KEY`.

기동 시 마이그레이션. 핀이 깨진 테넌트가 있어도 프로세스는 뜬다. HTTP 읽기는 허용한다. MCP Tool은 질의에 걸린 불일치 스토어가 있을 때만 `ontology_version_mismatch`.

## 테스트

TDD. 메모리 어댑터와 `sqlite::memory:`로 고정한다.

- domain: 이름, id_keys, bump 누락, connection, 부분 매핑 저장, 스냅샷 warning
- persist: 온톨로지 왕복, If-Match 412, 매핑 PUT 후 스토어 핀 갱신, cascade delete
- ingest-spec: required 누락 409, 관계 properties 포함
- query M7a: 파일럿 `WORKS_AT`, 2 스토어 merge, 구 핀 중복 호스팅 실패, 질의와 무관한 구 핀 스토어 무시, 미매핑 속성 `coverage_miss`, `$store_id` 허용, `$__loom_x` 거부
- query M7b: OPTIONAL MATCH null 유지, WITH·UNWIND·OR, 단일 스토어 가변 길이, 교차 스토어 OPTIONAL left outer, 교차 스토어 가변 길이·OR 거부
- neo4j·memgraph·puppygraph·hydradb: fragment rewrite 단위 테스트. `LOOM_TEST_<KIND>_URL`이 있으면 introspect·조회·교차 스토어 join 통합 테스트
- qdrant: 임베딩 설정·벡터 매핑 검증. `LOOM_TEST_QDRANT_URL`이 있으면 introspect와 `query` 검색 통합 테스트
- pgvector: 매핑 검증. `LOOM_TEST_PGVECTOR_URL`이 있으면 introspect와 `query` 검색 통합 테스트
- query 편의 문법: 그룹 `count`, 별칭, `IN`·문자열·`IS NULL` 조건, 빠진 `$param`, 잘못된 입력에서 패닉 없음
- query 집계: `min`·`max`·`sum`·`avg`·`collect`·`count(DISTINCT)`의 그룹·빈 결과·타입 오류
- 라이브 상한: 실행기가 거르는 조건도 상한 초과면 실패하고, `IN`·문자열·`IS NULL`·date·`<>`·`NOT`·`OR`·`ORDER BY`·집계는 상한보다 큰 그래프에서 내려간다
- mcp: Resource 목록이 매핑 생성 후에야 mapping URI를 포함. 잘못된 Tool 인자와 `vector_search` 표시
