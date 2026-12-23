# ARCHITECTURE.md

loom의 컴포넌트 *간* 불변 계약과 인터페이스 형태. 컴포넌트 *내부*는 각 `DESIGN.md`를 본다.

## 1. 계약사항

1. **온톨로지가 중심이다.** 적재(Stage1)와 에이전트 사용(Stage2)은 동일 테넌트 Canonical Ontology에 정렬된다.
2. **Canonical Ontology의 정본은 `tenants/<tenant_id>/ontology.yaml`이다 (SSOT).** 논리 모델만 담는다(`name`, `id_keys`, `properties`, `extract_hints`, `search_hints`). 루트에 별도 `ontology/` 패키지·전역 YAML 정본을 두지 않는다. HydraDB·PuppyGraph·DB·UI도 정본이 아니다. 관리 UI/API를 두더라도 export/sync 대상은 테넌트 YAML이어야 한다.
3. **테넌트는 여러 스토어의 묶음이다.** 배치는 `tenants/<tenant_id>/`에 둔다: `ontology.yaml`(논리) + `stores/<store_id>/catalog.yaml`(백엔드·원천·mappings·`hosts`). Canonical YAML에 `source_mapping`·`backend`·`hosts`를 넣지 않는다.
4. **스토어당 백엔드는 하나만 고른다 (`hydra` \| `puppy`).** 테넌트는 Hydra 스토어와 Puppy 스토어를 함께 둘 수 있다. 구 모델의 “테넌트당 백엔드 하나 / `backend: both`”는 폐기한다.
5. **Stage1 적재 구현체는 Pipeline이다.** 스토어 `backend: hydra`면 온톨로지 정렬 추출·적재. `backend: puppy`면 추출 없이 `puppy_schema`/catalog 배포만. 배치는 **스토어 단위**로 돈다.
6. **Stage2 사용 구현체는 MCP이다.** 에이전트는 **온톨로지-가드된 Cypher**와 **통합 `search_entities`**로 질의한다. **MCP 인스턴스 1개 = 테넌트 1개 + `ontology_version` 1개** (멀티 스토어). **To-Be (M8):** 쿼리 플래너·실행기가 동일 스토어 연속 홉은 푸시다운하고, 스토어 경계에서만 바인딩 주입·해시 조인·다홉을 수행한다. UNION-only로 교차 스토어 결과를 합치지 않는다. 무가드 raw Cypher는 노출하지 않는다. **As-Is (M5~M7):** 계약·골격만; 현행 단일 백엔드 코드는 M8 전까지 남을 수 있다 — [mcp/DESIGN.md](mcp/DESIGN.md).
7. **`pending_review`는 폐기하지 않는다.** `reason`으로 원인을 구분한다: 스키마 미정의(`unknown_type` / `unknown_relationship`), 검증 실패(`validation_failure`), 엔티티 해석 모호(`identity_ambiguous`). 재처리 경로는 reason별로 다르다(§5.4).
8. **정형 데이터를 HydraDB에 이중 복사하지 않는다.** Puppy 스토어는 원천 DB에 데이터를 두고 PuppyGraph로만 조회한다.
9. **백엔드 제품은 self-host HydraDB와 self-host PuppyGraph다.** 스토어가 모드를 고르고, Puppy일 때 원천 DB를 catalog로 연결한다.
10. **`compiler/`만 테넌트 ontology YAML + 각 store catalog를 해석해 산출물을 만든다.** Pipeline·MCP는 컴파일 산출물만 소비한다. 스토어 `catalog.yaml`의 `ontology_version`은 테넌트 ontology SSOT와 **문자열 완전 일치**해야 하며, 불일치 시 compiler 실패·MCP 기동 거부(경고·호환 범위 없음). 테넌트 내 전 스토어는 동일 핀.
11. **저장소(Hydra/PG) 데이터 모델·PK에서 `tenant_id` 컬럼/속성은 폐기하고 `store_id`로만 격리한다. 카탈로그 YAML의 `tenant_id`는 소속 표기용 메타데이터이며 생략 가능(있으면 디렉터리 `tenants/<id>`와 일치).** 본그래프·`PendingReview`의 모든 노드/관계에 `store_id`를 넣고, MERGE/조회 템플릿에 포함한다. 스키마/`validation` pending은 동일 그래프 내 `:PendingReview` 라벨로 본그래프와 분리한다.
12. **엔티티 해석(ER)·벡터 인덱스는 Hydra 스토어에만 해당한다.** Active 노드/엣지의 정본은 HydraDB다. PostgreSQL은 식별·후보 추론용 **파생 인덱스**(및 Rejected 보관)이며 두 번째 쓰기 원천이 아니다. PuppyGraph는 네이티브 벡터 검색이 없고, Puppy Stage1에 ER/임베딩 파이프라인을 두지 않는다.
13. **Hydra 보조 PostgreSQL은 aura NS 인스턴스를 우선 사용한다.** `aura` 네임스페이스에 PG(예: CNPG `aura-pg` / pooler)가 있으면 그에 연결하고, 없으면 **aura와 동일 major 버전·동일 계열(CNPG)** 로 설치한다. loom 객체는 공용 인스턴스 안 **`loom` 스키마**에만 둔다(aura 앱 스키마와 분리). PK·스코프 키는 `store_id`.
14. **교차 조인 키는 온톨로지 entity `id_keys`다** (단일·복합 허용). 내부 그래프 element id로 조인하지 않는다. 스토어 catalog의 `hosts.entities` / `hosts.relationships`가 푸시다운 커버리지다. 동일 타입이 여러 스토어에 호스팅되면 **양쪽(해당) 조회 후 `id_keys`로 병합·중복 제거**가 기본이다(`hosts.priority`는 Defer).

```mermaid
flowchart LR
  Ont["tenant_ontology_yaml"]
  Stores["stores_catalogs"]
  Comp[compiler]
  Ont --> Comp
  Stores --> Comp
  Comp --> Pipe[Pipeline]
  Comp --> Mcp[MCP]
  Pipe -->|hydra_store| Hydra[HydraDB]
  Comp -->|puppy_store_schema| Puppy[PuppyGraph]
  Mcp -->|federated_M8| Hydra
  Mcp -->|federated_M8| Puppy
```

## 2. 컴포넌트와 경계

| 컴포넌트 | 책임 | 비책임 |
|----------|------|--------|
| `tenants/<id>/` | `ontology.yaml`(SSOT) + `stores/<store_id>/` + [tenants/DESIGN.md](tenants/DESIGN.md)(스키마·배치 규칙) | 결정적 compile·잡 실행 |
| `skills/` | 에이전트 skill (`ontology-authoring` 초안 · `store-catalog-authoring` 미설계). `.cursor/skills` → 여기 | 결정적 compile·잡 실행 |
| `compiler/` | tenant ontology + store catalogs → 스토어별·테넌트 산출물 (Python) | 잡 실행·에이전트 I/O |
| `pipeline/` | Stage1 (스토어 모드별; Hydra면 ER·임베딩 동기화) (Python) | 에이전트 검색·교차 스토어 조인 |
| `mcp/` | Stage2 가드 도구 + **To-Be** `engine`(플래너·실행기) (Python) | 문서 추출·배치 적재 |
| HydraDB | Hydra 스토어 Active 지식 그래프 정본 | 정형 원본 저장·네이티브 벡터 ANN(가정하지 않음) |
| PostgreSQL (Hydra 보조) | ER/검색·Rejected — aura NS PG 우선, 스키마 `loom`, 스코프 `store_id` | Active 그래프 정본·aura 앱 스키마 |
| PuppyGraph | Puppy 스토어 정형 그래프 조회 | 지식 쓰기 저장소·네이티브 벡터 검색 |

내부 설계: [tenants/DESIGN.md](tenants/DESIGN.md), [compiler/DESIGN.md](compiler/DESIGN.md), [pipeline/DESIGN.md](pipeline/DESIGN.md), [mcp/DESIGN.md](mcp/DESIGN.md).

## 3. Canonical Ontology 형태

정본은 **`tenants/<tenant_id>/ontology.yaml`** — **논리 스키마만**. `ontology_version` 필드의 **단일 정본(SSOT)** 이다.

**파일럿 최소 세트 (확정 2026-12-15):** entities `Person`·`Organization`; relationship `WORKS_AT` (`Person`→`Organization`). 예: [tenants/demo/ontology.yaml](tenants/demo/ontology.yaml) (`ontology_version: "0.1.0"`). `dart`는 0.4.1로 확장했다(엔티티 12·관계 21, `WORKS_AT` → `OFFICER_OF`, Organization 식별·분류 속성, 재무 집계·상세 6타입, Person 소속 `corp_code`): [tenants/dart/ontology.yaml](tenants/dart/ontology.yaml).

```yaml
ontology_version: "0.1.0"
entities:
  - name: Person
    id_keys: [ext_id]
    properties:
      - name: ext_id
        type: string
        required: true
      - name: name
        type: string
    extract_hints:
      aliases: [person, employee]
    search_hints:
      filterable: [name]
  - name: Organization
    id_keys: [ext_id]
    properties:
      - name: ext_id
        type: string
        required: true
      - name: name
        type: string
    extract_hints:
      aliases: [org, company]
    search_hints:
      filterable: [name]
relationships:
  - name: WORKS_AT
    from: Person
    to: Organization
    properties: []
    extract_hints:
      aliases: [works at, employed by]
    search_hints:
      default_direction: out
```

규칙:
- `entities[].name` / `relationships[].name`는 테넌트 온톨로지 내 유일.
- `relationships[].from` / `to`는 선언된 entity name여야 한다.
- `backend`, `source_mapping`, `hosts` 필드를 Canonical에 두지 않는다.
- `id_keys`는 단일·복합 모두 허용. 교차 스토어 조인 키로 쓰인다(§1.14). 멤버는 `required: true`; 값은 스토어 간 같은 원천 식별자.
- 이름은 정규식 규칙을 따르고, 예약 속성 `store_id`·`tenant_id`·`bindings` 및 entity `PendingReview`는 금지. compiler `validate_ontology`가 compile 시 강제한다.
- 필드 표·작성 규칙 상세: [tenants/DESIGN.md](tenants/DESIGN.md).

### 스토어 catalog (`tenants/<tenant_id>/stores/<store_id>/catalog.yaml`)

저장소(Hydra/PG) 데이터 모델·PK에서 `tenant_id` 컬럼/속성은 폐기하고 `store_id`로만 격리한다. 카탈로그 YAML의 `tenant_id`는 소속 표기용 메타데이터이며 생략 가능(있으면 디렉터리 `tenants/<id>`와 일치).

```yaml
store_id: hydra
# tenant_id: dart   # 선택 메타. 있으면 tenants/dart 와 일치. Hydra/PG 격리 키 아님.
backend: hydra                 # hydra | puppy (스토어당 하나만)
ontology_version: "0.1.0"      # 반드시 tenants/<id>/ontology.yaml 과 동일; 불일치 시 compile/MCP 거부
hosts:
  entities: [Person, Organization]
  relationships: [WORKS_AT]
sources: []                    # puppy일 때 원천 연결
mappings:                      # puppy일 때 entity/relationship → 테이블; 논리 키 = 온톨로지 속성명
  entities: {}
  relationships: {}
```

Puppy 스토어 예:

```yaml
store_id: puppy
backend: puppy
ontology_version: "0.1.0"
hosts:
  entities: [Person, Organization]
  relationships: [WORKS_AT]
sources:
  - name: primary
    type: postgresql
    secret_ref: env:PUPPY_PG
mappings:
  entities:
    Organization:
      catalog: primary
      schema: dart
      table: organizations
      fields:
        ext_id: ext_id
        name: name
  relationships: {}
```

## 4. compiler 산출물 (컴포넌트 간)

입력: `tenants/<tenant_id>/ontology.yaml` + `tenants/<tenant_id>/stores/*/catalog.yaml`.

| 산출물 | 언제 | 소비자 |
|--------|------|--------|
| `extract_schema` | 스토어 `backend: hydra` | Pipeline 추출·분류 |
| `hydra_load_templates` | 스토어 `backend: hydra` | Pipeline MERGE (`store_id`·임의 `id_keys` 바인딩) |
| `document_mappings` | hydra이고 `mappings.documents`가 있을 때 | Pipeline 문서 결정적 추출(§3) |
| `puppy_schema.json` | 스토어 `backend: puppy` | Pipeline 배포 / PuppyGraph |
| `mcp_tool_descriptors` | 테넌트 단위(항상) | MCP (허용 타입·도구·스토어 목록/`hosts`·타입별 `id_keys`/properties·관계 endpoint) |

**Hydra 물리 식별(2026-12-20, HydraDB v0.6.0 실측):** HydraDB는 노드를 정수 `id`로만 식별하고(`MERGE (n {id: …})`), 문자열·복합 키 MERGE·`$param` SET·null/누락 필드 행을 받지 않으며 배치 파라미터 원소 수(`client_query_batch_items`)와 단일 쿼리 `RETURN` 행 수를 모두 **1,024개**로 제한한다. 그래서 논리 계약(`store_id`+`id_keys`, 교차 스토어 조인)은 그대로 두고 **속성으로 저장**하며, 물리 `id`만 안정 해시로 만든다: 노드 `id` = `H(store_id, Label, id_keys 값…)`, 엣지 `id` = `H(store_id, REL, from.id, to.id)`(`H` = blake2b-64 상위 비트 제거, 0 ≤ id < 2^63). 적재 배치는 같은 물리 `id` 행의 속성을 먼저 병합한 뒤 속성 집합이 같은 행끼리 묶어 1,000개 이하 청크로 `UNWIND $rows … MERGE (n {id: row.id}) SET n:Label, n.<prop> = row.<prop>`(노드) / `MATCH (a:From {id: row.from_id}), (b:To {id: row.to_id}) MERGE (a)-[r:REL {id: row.id}]->(b) SET r.<prop> = row.<prop>`(엣지)를 실행하고, 후보 조회는 `ORDER BY n.id SKIP/LIMIT 1024`로 페이지네이션한다. 조회는 속성(`store_id`·`id_keys`)으로 한다. `:PendingReview`도 같은 방식(2026-12-23): 물리 `id` = `H(store_id, "PendingReview", fingerprint)`, `UNWIND $rows … MERGE (p {id: row.id}) SET p:PendingReview, p.<필드> = row.<필드>`(`fingerprint`·`reason`·`raw_type`·`payload`·`source_id`·`run_id`·`ontology_version`·`created_at`), 중첩 `payload`는 JSON 문자열.

compiler는 `hosts`(⊆ 온톨로지, 관계 호스팅 시 양 끝 entity 호스팅, 전 타입 최소 1 스토어)를 검증하고 위반 시 실패한다. Puppy schema의 라벨·속성명은 온톨로지 이름 그대로다.  
스토어별 산출물에는 `ontology_version`, `store_id`, `backend`(및 선택 메타 `tenant_id`)를 포함한다. 테넌트 MCP descriptors에는 스토어 목록과 커버리지가 들어간다. 상세: [compiler/DESIGN.md](compiler/DESIGN.md).

**로드·compile (M6):** `compiler.load.load_tenant`가 `ontology.yaml` + `stores/*/catalog.yaml`을 읽고, store `ontology_version` ≠ SSOT이면 실패한다. `compiler.validate.validate_ontology`가 이름 정규식·예약어·`id_keys`/`filterable` 불변을 검사한다. `validate_store_hosts` / `validate_hosts_coverage`가 `hosts` ⊆ 온톨로지·관계 엔드포인트·전 타입 ≥1 스토어·Puppy 호스팅 타입 mappings를 검사한다. `compiler.compile.compile_tenant`가 스토어별 산출물(`store_id`·`backend`)과 테넌트 `mcp_tool_descriptors`(`stores[]`·`hosts`·`entities`/`relationships` detail)를 발행한다. Hydra `extract_schema` 범위는 스토어 `hosts`(타입·속성 키 정렬로 결정적). MERGE Cypher는 `$store_id` 바인딩. golden/pytest = `compiler/tests/goldens` (`demo`/`dart` `compile_tenant` + 복합 `id_keys` artifacts).

**결정(2026-12-18, 모양 2026-12-20):** 문서 원천의 결정적 매핑(서식·의미 코드·표 열 → 속성)은 Hydra 스토어 `catalog.yaml`의 `mappings.documents`에 둔다(Puppy `mappings`는 테이블 매핑으로 그대로). 키 = `DOCUMENT-NAME@ACODE`(서식 코드, 문자열). XML이 아닌 거래소 HTML 원문(xforms, 의미 코드 없음)은 `<title>`(`회사/서식명/(날짜)서식명`)의 두 번째 구간에서 공백을 뺀 서식명(예: `타법인주식및출자증권취득결정`)이 키이고 `acode`·`form_name`도 그 값이다. HTML 서식은 코드가 없으므로 `labels`·`tables`(아래 H2)로만 값을 읽는다. 정정 공시 앞머리의 정정 표(`정정전`·`정정후` 칸이 있는 표)는 읽지 않는다 — 본문에 정정 후 값이 다시 실리고, 라벨이 정정 표에서 먼저 잡히면 정정 전 값이 된다. 값 = 문서 1건이 만드는 노드·엣지 목록 `emit`:

```yaml
mappings:
  documents:
    "12020":
      title: 독립이사 선임·해임·중도퇴임
      emit:
        - {as: org, entity: Organization, set: {ext_id: "${doc.corp_code}"}}
        - {as: person, each: DSM_NM, entity: Person,
           set: {ext_id: "${doc.corp_code}:${val.DSM_NM}:${val.DSM_BTH}", name: "${val.DSM_NM}"}}
        - {each: DSM_NM, relationship: OFFICER_OF, from: person, to: org,
           set: {position: 독립이사, resigned_at: "${val.TRM_END_DT}"}}
```

- 항목은 `entity` 또는 `relationship` 중 하나. `set` 키 ⊆ 온톨로지 속성(엔티티는 `id_keys` 전부 필수). 엣지의 `from`/`to`는 앞선 항목의 `as` 이름이고 타입이 관계 끝점과 같아야 한다. 타입은 스토어 `hosts` 안에 있어야 한다.
- `each: <CODE>`는 그 코드를 가진 표 행(`TR`)마다 1회 생성. 없으면 문서당 1회. 행 항목은 문서 항목을 참조할 수 있고 반대는 안 된다.
- `when: {<CODE>: <문자열 | 문자열[]>}`(선택)는 해당 코드의 `${val.<CODE>}`(행 항목이면 그 행, 아니면 문서 첫 셀)가 지정 값(목록이면 원소 중 하나)과 같을 때만 항목을 생성한다. 불일치면 그 항목(과 종속 엣지)을 건너뛴다. 값이 `null`(YAML `~`)이면 그 코드가 없거나 값이 `-`·빈값일 때만 생성한다(예: 자회사 대리 공시 표지가 없을 때만 보고 회사 엣지). 값이 `{re: <정규식>}`이면 값이 있고 정규식이 값 안에서 찾아질 때, `{not_re: <정규식>}`이면 값이 있고 찾아지지 않을 때만 생성한다(예: 당사자 이름에 법인격 표지가 있으면 `Organization`, 없으면 `Person`).
- 값은 문자열 보간 `${doc.<필드>}`(`rcept_no`·`rcept_dt`·`corp_code`·`corp_name`(목록 행)·`report_nm`·`is_correction`·`acode`(서식 코드 — 여러 서식이 YAML 앵커로 같은 `emit`을 공유할 때 출처 구분)·`form_name`(본문 `DOCUMENT-NAME` 텍스트, 정정 표시 없는 서식명)) · `${val.<CODE>}`(셀 `AUNITVALUE`, 없으면 표시 텍스트. 문서 머리 `SUMMARY/EXTRACTION` 코드도 문서 수준 셀로 읽는다) · `${text.<CODE>}`(표시 텍스트) · `${ym.<CODE>}`(`YYMMDD` 6자리 생년월일 또는 `YYYYMM` → `yyyymm`, `YY < 20`이면 `20YY`·아니면 `19YY`, 형식 불일치면 null) · `${bizr.<CODE>}`(`XXX-XX-XXXXX` 또는 10자리 사업자등록번호 → 숫자 10자리, 형식 불일치면 null) · `${jurir.<CODE>}`(`XXXXXX-XXXXXXX` 또는 13자리 법인등록번호 → 숫자 13자리, 해외 등록번호 등 형식 불일치면 null) · `${date.<CODE>}`(`YYYY.MM.DD`·`YYYY-MM-DD`·`YYYY년 MM월 DD일`·`'YY.MM.DD`·`YY.MM.DD`(→`20YY`), 끝 `.` 허용 → `yyyymmdd`, 형식 불일치면 null) · `${norm.<CODE>}`(조직 이름 키: NFKC·공백·법인격 표기(`(주)`·`주식회사` 등)·끝 괄호 주석·끝 각주 표시(`※1`·`*1`·`주1)`·`註1)`)·끝 `외 N인`·`외 N명`·`외 N개사`(반복) 제거, 소문자 영숫자·한글만. `${norm.doc.<필드>}`는 `doc` 필드에 같은 정규화). `${<참조>|<참조>…}`는 앞에서부터 처음 null이 아닌 값(예: 자회사 대리 공시와 자회사 본인 공시가 같은 이벤트 키를 쓰도록 `${norm.SC_SUB|norm.doc.corp_name}`). 값이 `-`·빈값이면 null이고, 문자열 중간 null이면 전체 null. 변환은 대상 속성 타입(`float` 쉼표 제거, `bool` Y/N)을 따르고 id 키가 null이면 그 항목은 건너뛴다. 표에 없는 코드는 추측하지 않는다.
- **LLM 과업 항목(H3):** `{each?, llm: <관계>, from?: <as>, text: "<보간>", fill?: [<관계 속성>…], set?: {…}}` — 셀 서술(예: 임원 주요경력 `SH5_SKL`)에서 주어가 정해진 관계만 모델이 뽑는다. 주어 = `from`(앞선 항목 `as`, 관계 `from` 타입), 목적어 = 관계 `to` 타입(`id_keys`가 `[ext_id]`이고 `name` 속성이 있어야 함), 목적어 `ext_id` = 정규화 이름. 모델은 목적어 이름과 `fill` 속성만 채우고(`<속성>_values` 힌트가 있으면 열거로 닫고, 관계 `llm_hint`가 있으면 프롬프트에 덧붙이고, `llm_skip_names`의 이름은 버림), `set`은 고정 속성. `text`가 null이면 건너뛴다. Pipeline은 이 항목을 `text` = 셀 원문, `fields._llm` = 과업으로 ingest 행 1개로 내보내고, 모델이 있을 때만 추출한다. `from`을 생략하면 **양끝 과업**: 모델이 `from`·`to` 이름을 모두 채우고(양쪽 타입 모두 위 `[ext_id]`+`name` 조건, `ext_id` = 정규화 이름), 방향은 관계 정의와 `llm_hint`로만 정한다(예: B001 합병 서술 → `ABSORBED_BY` 소멸→존속). 근거 게이트: 뽑은 이름(양끝이면 둘 다)과 채운 `position` 류 문자열 값이 원문에 그대로(공백 무시) 있고, 양끝이면 두 이름의 정규화 값이 달라야 통과, 아니면 `evidence_review`. 방향 오류는 게이트로 못 거르므로 gold로 잰다.
- **코드 없는 서식·전치 표(표 파서, H2):** 서식 항목에 `labels`·`tables`·`transposed`·`anchors`(선택)를 두면 Pipeline이 라벨·표 머리글·전치 열·기준 행을 **가상 코드**(`[A-Z][A-Z0-9_]*`, 실제 코드와 겹치지 않게 서식별 접두 권장)로 바꿔 셀처럼 넣는다. 이후 `emit`·`each`·`when`·보간은 위 규칙 그대로다.
  - `labels: {<CODE>: <라벨 | 라벨[]>}` — 같은 행에서 라벨 셀 바로 다음 **물리 셀**(COLSPAN 펼치기 전) 텍스트가 문서 수준 값. 라벨 비교는 공백·앞 번호(`1.`·번호 빠진 `.`·`가.`·`(1)`·`-`·`※`)·끝 `:`를 무시한다. 목록이면 앞 원소가 우선(문서에 있고 값이 `-`·빈값이 아닌 첫 원소), 같은 라벨은 문서 순서 첫 일치만. 여러 서식이 앵커로 공유할 때 서식별 표기 차이를 목록으로 흡수한다.
  - `amount_unit: {codes: [...], units: {<단위>: <배수>}}`(선택, 서식 수준)는 `labels` 코드에 표의 `amount_unit`과 같은 규칙을 문서 전체 `단위 : X` 표기로 적용한다.
  - `tables: [{section?, header, columns, skip?, until?, amount_unit?}]` — `section`(선택)은 `TITLE@AASSOCNOTE`가 그 값인 장 안의 표만(정정 `CORRECTION` 장의 정정 전 표 배제). `header`(목록 — 원소가 목록이면 그중 하나만 있으면 됨, 예 `[[청구일자, 청구일]]`)를 머리글에 모두 가진 표마다, `ROWSPAN`·`COLSPAN`을 펼친 본문 행 1개 = 행 1개. 머리글은 `TH` 행이고, `TH`가 없는 표는 `header`를 모두 가진 첫 행이 머리글·그 뒤 행이 본문이다. `until`(선택, 라벨 목록)은 그 라벨(`labels`와 같은 비교) 셀이 있는 첫 행 앞에서 본문을 끝낸다 — 한 표 안에 여러 소표가 이어진 서식용. `columns: {<CODE>: "<머리글>[#n]"}`(`#n` = 같은 머리글 칸 중 n번째, 1부터). 값에 목록을 주면 `labels`처럼 대체 머리글 — 행마다 `-`·빈 값을 건너뛴 첫 값(운용자금·조달자금처럼 한쪽만 채우는 열). 머리글이 두 줄(`TH` 행 여러 개)이면 모든 `TH` 행을 펼쳐 머리글로 본다. `skip`(선택) 값과 같은 칸(공백 무시)이 있는 행(`소 계` 등)은 제외. `amount_unit: {columns: [...], units: {<단위>: <배수>}}`(선택)는 장 안 `단위 : X` 표기가 한 종류이고 `units`에 있으면 해당 열 숫자(쉼표·공백·앞 `약` 제거)에 배수를 곱한다. 장 안 단위가 여러 종류면 그 표와 바로 앞 표(거래소 HTML의 `(단위 : 원, 주)` 제목 표)의 표기만 보고 한 종류일 때 같은 규칙. 그래도 복수이거나 미등록 단위면 null — 단위를 추측하지 않는다(단위 비교는 공백 무시). 칸 값 끝에 `units`의 단위가 붙어 있으면(`2,300,000,000원`) 그 칸은 그 단위를 쓴다.
  - `transposed: {<CODE>: <원천ACODE>}` — 한 표(`TABLE`)의 행(`TR`)마다 같은 `ACODE`/`AUNIT` 셀이 당사자 열 수만큼 나란히 놓인 전치 요약 표(`C009` 당사회사 요약 `TK_CRP`·`TK_SEC` 등)에서, 지정한 원천 코드가 모두 같은 열 수로 나타나는 표마다 열 1개 = 가상 행 1개로 묶는다.
  - `anchors: {<CODE>: {each: <행CODE>, from: <셀CODE>, when?: {…}}}` — `<행CODE>` 행(원천 행 + `tables`·`transposed` 가상 행) 중 `when`을 만족하는 첫 행의 `<셀CODE>` 값을 문서 수준 가상 코드로 올린다(예: 주주 표 첫 행 최대주주 본인 `SH5_MAJ_NM`, 전치 합병 표 `MG_PARTY_SEC=M1` 존속회사 `MG_SURV_NM`).
- compiler는 이 규칙을 검증하고 hydra 산출물 `document_mappings`(서식 코드 정렬)로 내보낸다. Pipeline이 이를 읽어 `fields` 행을 만든다.

## 5. Stage1 Pipeline 인터페이스

### 5.1 배치 메타

```json
{
  "run_id": "uuid",
  "tenant_id": "dart",
  "store_id": "hydra",
  "ontology_version": "0.1.0",
  "backend": "hydra",
  "source_version": "string",
  "started_at": "ISO-8601"
}
```

`tenant_id`는 배치 관측·로그용 메타. Hydra/PG 쓰기 스코프는 **`store_id`**.

### 5.2 모드별 경로

| 스토어 `backend` | Pipeline 동작 |
|------------------|----------------|
| `hydra` | ingest → extract → normalize → ER(임베딩·후보) → Active MERGE / ER Pending / Rejected / 스키마·검증 `pending_review` |
| `puppy` | `puppy_schema.json` + catalog 배포만 (추출·ER·Hydra 적재·임베딩 없음) |

### 5.3 추출 payload (Hydra 스토어)

Extract 단계 산출(정규화 전). Pipeline만 소비한다. 적재·pending 기록 시 `store_id`를 모든 노드/관계(및 `:PendingReview`)에 부여한다.

```json
{
  "entities": [
    { "type": "Person", "properties": { "ext_id": "p-1", "name": "Ada" } }
  ],
  "relationships": [
    {
      "type": "WORKS_AT",
      "from_type": "Person",
      "from_keys": { "ext_id": "p-1" },
      "to_type": "Organization",
      "to_keys": { "ext_id": "o-1" },
      "properties": {}
    }
  ]
}
```

**열린 질문:** 인용 근거(`evidence_quote`·`chunk_id`) 필드 추가 여부 — [ROADMAP.md](ROADMAP.md) 미결정.

정규화 통과분에는 `store_id`·`source_id`가 붙고, 실패분은 §5.4 `reason`으로 `:PendingReview` write-intent가 된다. 상세: [pipeline/DESIGN.md](pipeline/DESIGN.md).

### 5.4 `pending_review` / ER 분류 (Hydra 스토어)

| `reason` / 상태 | 조건 | 재처리·승격 |
|-----------------|------|-------------|
| `unknown_type` / `unknown_relationship` | 온톨로지에 없는 타입·관계 | 테넌트 ontology YAML 확장 → 버전 bump → compiler → 재처리 잡. 격리: `:PendingReview` + `store_id` |
| `validation_failure` | 필수 키 누락·타입 불일치 등 | `extract_hints` 보강 후 재추출, 또는 수동 보정 후 재투입. 격리: `:PendingReview` + `store_id` |
| `evidence_review` | LLM 추출 관계의 근거 게이트 미통과(목적어·채운 값이 원문에 그대로 없음) | 사람 검수 후 수동 보정·재투입 또는 폐기 표시. 격리: `:PendingReview` + `store_id` |
| `identity_ambiguous` (ER Pending) | `id_keys` 불일치·이름/벡터 후보가 다른 Active를 가리킴(하드 충돌) 또는 벡터 유사도 중간 밴드 | **수동** Active 승격 또는 Rejected. Active 본그래프를 오염시키지 않음. **벡터만으로 Active 병합 금지** (`id_keys` 정확 매칭만 Active merge) |
| Rejected | 유사도가 낮은 밴드(또는 수동 거절) | `loom` 스키마 별도 테이블에 보관. 그래프 Active에 넣지 않음 |

스키마/`validation` pending과 ER Pending·Rejected는 폐기하지 않는다. Active 승격은 수동이다.
**저장 위치 혼용 금지:** 스키마/`validation`/근거(`unknown_*` · `validation_failure` · `evidence_review`)는 Hydra `:PendingReview`만; `identity_ambiguous`(ER Pending)와 Rejected는 Postgres `loom`만(상세 DDL·write-intent: [pipeline/DESIGN.md](pipeline/DESIGN.md)).

### 5.5 적재·인덱스 경계

- **Hydra Active**: 물리 `id`(`H(store_id, Label, id_keys…)`)로 `MERGE`하고 `store_id`·`id_keys`·적재 props는 속성으로 `SET`(복합 키 포함). 관계도 `id`로 `MERGE`. 일괄 배치 로드.
- **Hydra 파생 인덱스 (PostgreSQL)**: 배포는 §1.13(aura NS 우선 · 없으면 aura 동버전 설치 · 스키마 `loom`). DDL은 [pipeline/DESIGN.md](pipeline/DESIGN.md) — PK/스코프 **`store_id`**. 그래프 정본의 투영; 임베딩은 노드 텍스트 + **1홉 관계 텍스트**; 이웃 1홉 변경 시 재임베딩; `source_version` / `updated_at`으로 replay.
- **Puppy**: 원천 ETL·ER·벡터 인덱스 없음. schema/catalog 배포만.
- 재실행 idempotent.

상세: [pipeline/DESIGN.md](pipeline/DESIGN.md). 런타임 배치 메타·MERGE·`:PendingReview`·`loom` PK/`IndexSyncCursor` = `store_id` (M7). Argo WorkflowTemplate/Cron도 `store_id`를 넘기고 catalog/sources는 `tenants/<id>/stores/<store_id>/`.

## 6. Stage2 MCP 인터페이스

### 6.0 상태: M5 As-Is vs M8 To-Be

| 시점 | 내용 |
|------|------|
| **M5 (현재 문서·골격)** | 계약·디렉터리·descriptors **인터페이스**만. `run_cypher` / `search_entities`가 플래너·실행기를 통한다는 것은 **목표 구조**. 실행 엔진 미구현 |
| **M6–M7** | compiler·pipeline이 멀티 스토어·`store_id`를 따름. MCP 런타임은 아직 단일 백엔드 As-Is일 수 있음 |
| **M8** | `mcp/engine` 구현: 푸시다운·바인딩·교차 조인·다홉. 도구 진입점은 엔진만 호출 |

### 6.1 배포 모델 (To-Be)

**인스턴스 1개 = 테넌트 1 + `ontology_version` 1** (하위 스토어 N개).  
멀티 온톨로지 버전을 한 프로세스에서 맵으로 서빙하지 않는다.

### 6.2 도구 (최소 집합)

| Tool | 인자(요지) | 동작 |
|------|------------|------|
| `list_entity_types` | — | 로드된 온톨로지 entity 목록 |
| `list_relationship_types` | — | relationship 목록 |
| `search_entities` | `query?`, `type?`/`types[]?`, `filters?`(exact), limit | **하나의 검색 도구.** **To-Be:** 엔진이 `hosts`·백엔드별로 라우팅(Hydra `loom`/exact, Puppy exact/그래프) 후 필요 시 `id_keys` 병합. 결과 형태 통일 |
| `run_cypher` | `query`, params? | **온톨로지-가드 Cypher**(읽기 전용). **To-Be:** 엔진이 동일 스토어 패턴 푸시다운, 경계에서 바인딩·조인. Hydra 구간은 `store_id` 강제. 쓰기·절차·가드 밖 심볼 거부 |

패턴: **`search_entities` → 시드 → `run_cypher`**. 에이전트는 스토어·PG vs 그래프를 고르지 않는다.

### 6.3 가드 (To-Be)

1. type/predicate·Cypher 라벨/관계 ⊆ 테넌트 온톨로지 허용 목록. 아니면 거부 + 허용 목록 힌트.
2. Hydra 스토어 조회는 `store_id` 조건 필수.
3. `run_cypher`는 읽기 전용; 무가드 raw / 쓰기 / 허용 밖 심볼 거부.
4. `search_entities`의 `loom` 경로는 Hydra 스토어만. Puppy만 해당되는 요청의 의미 검색이면 `error=loom_unavailable`(exact/`filters`만).
5. 핀과 ontology SSOT / store catalog 버전 불일치는 **기동 거부**.
6. 교차 스토어 결과는 UNION-only로 끝내지 않는다 — 경계 조인·다홉은 엔진이 수행(§1.6·§1.14).

상세: [mcp/DESIGN.md](mcp/DESIGN.md).

## 7. 버전 일치

- **SSOT:** `tenants/<tenant_id>/ontology.yaml`의 `ontology_version`.
- 모든 store `catalog.yaml` 핀 · Pipeline 배치 · MCP 인스턴스 핀 = SSOT와 **문자열 완전 일치**. 불일치 → compiler 실패 · MCP 기동 거부.
- bump: 테넌트 ontology YAML 변경 → 전 스토어 catalog 핀 갱신 → compiler → Pipeline/MCP 재배포.
- `unknown_*` pending만 온톨로지 bump 후 재처리. `validation_failure`·`identity_ambiguous`·Rejected는 §5.4 경로(수동 승격 포함).

## 8. 향후 확장 (Defer): Action 레이어

M0~M4 및 M5 골격 범위 밖([ROADMAP.md](ROADMAP.md))이며, 도입 시 아래 경계를 따른다.

- **API 단일화:** 원천 DB 직접 쓰기를 두지 않고 도메인 API 호출로 통일해 스토어 백엔드와 무관하게 동작한다. 트랜잭션·권한·감사는 대상 API가 담당한다.
- **논리/물리 분리:** 테넌트 `ontology.yaml`은 `entity` 타입에 논리 액션(이름·입력 스키마)만 선언하고, store 또는 테넌트 바인딩 catalog가 엔드포인트·`secret_ref`를 둔다.
- **컴파일/실행:** `compiler/`가 허용 `(entity_type, action)`만 `mcp_tool_descriptors`에 발행하고, `mcp/`는 읽기 전용 `run_cypher`와 분리된 가드 Action 도구로 실행한다.

상세 스케치: [tenants/DESIGN.md](tenants/DESIGN.md), [compiler/DESIGN.md](compiler/DESIGN.md), [mcp/DESIGN.md](mcp/DESIGN.md).

## 9. 관련 문서

- 일정: [ROADMAP.md](ROADMAP.md)
- 소개: [README.md](README.md)
- 워크플로: [AGENTS.md](AGENTS.md)
