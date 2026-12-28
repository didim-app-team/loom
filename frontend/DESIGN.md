# frontend — DESIGN

SPA **내부** 설계. API 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §5.

## Commands

```bash
cd frontend
npm install
npm test
npm run lint
npm run build
npm run dev
```

Vite는 `127.0.0.1:5173`에서 `/api`와 `/mcp`를 `127.0.0.1:8080`으로 프록시한다. 백엔드는 먼저 띄운다.

## 역할

테넌트, 하향 온톨로지, 스토어, 상향 스키마, 매핑을 편집·확인한다. 그래프 DB에 직접 붙지 않는다. 비정형 파일 선택·인스턴스 추출 UI는 1차에 두지 않는다.

## 스택

- Vite + React + TypeScript
- Tailwind CSS v4 (`@tailwindcss/vite`). 설정은 CSS `@import "tailwindcss"`, 별도 `tailwind.config.js`는 두지 않음
- shadcn/ui. 버튼·폼·테이블·다이얼로그·사이드바는 이 컴포넌트를 쓴다
- React Router Data Router (`createBrowserRouter`). 라우트는 `lazy`
- TanStack Query: 서버 상태. 4xx는 재시도하지 않음
- Zustand: dirty, 사이드바 등 UI 상태. Query 데이터를 복제하지 않음
- React Hook Form + Zod
- Vitest + Testing Library + MSW
- sonner 토스트
- 온톨로지 편집 캔버스는 `@xyflow/react` lazy chunk. 초기 배치는 `@dagrejs/dagre`. 노드 위치는 세션 UI 상태이고 온톨로지 문서에 넣지 않는다

로컬 개발은 Vite `server.proxy`가 `/api`와 `/mcp`를 백엔드 listen 주소로 넘긴다. 프로덕션 정적 파일은 백엔드가 같은 origin에서 서빙한다([deploy/SETUP.md](../deploy/SETUP.md)).

## 폴더

```
frontend/
  DESIGN.md
  package.json
  components.json
  vite.config.ts          proxy /api, /mcp. vendor는 rolldown codeSplitting
  src/
    main.tsx
    App.tsx                 Data Router, QueryClient
    app/                    routes, queryClient
    index.css
    components/ui/          shadcn
    components/layout/
    components/common/      PageHeader, AsyncState, Confirm/Conflict, IssueList, Guard
    components/ontology/
    components/store/
    components/mapping/
    routes/
    api/                    fetch, If-Match, 오류 파싱, queryKeys, 훅
    lib/                    issuePath, semver, propertyMap
    stores/workspace.ts
    schemas/                Zod. ARCHITECTURE §4 이름·타입
    test/                   MSW 하네스
```

## 화면

| 경로 | 화면 | 주요 동작 |
|------|------|-----------|
| `/` | 테넌트 목록·생성 | 검색, 생성, 삭제 확인 |
| `/t/:tenantId` | 테넌트 홈 | 버전, 스토어 수, 이름 변경, `/validate` 실행, 테넌트 삭제 |
| `/t/:tenantId/ontology` | 온톨로지 편집 | 그래프가 메인. 노드·관계 선택 시 상세 Dialog, YAML import/export, 초안 검증, 저장. 목록은 이름 목록이고 클릭 시 같은 Dialog |
| `/t/:tenantId/stores` | 스토어 목록 | kind·`connection`·`namespace` 등록, 핀 배지, 삭제 |
| `/t/:tenantId/stores/:storeId` | 스토어 | 접속 정보·수정, introspect, 스냅샷, 매핑 없을 때만 재핀, ingest-spec, 매핑 삭제, 스토어 삭제 |
| `/t/:tenantId/stores/:storeId/mapping` | 매핑 | 엔티티 `store_label`+`property_map`, 관계 `store_type`+`property_map` |

레이아웃: 왼쪽 사이드바, 오른쪽 본문. 사이드바 너비는 `12rem`이다. 사이드바는 전역 `테넌트 목록`과, 테넌트 안에서는 표시 이름 그룹 아래 `홈` `온톨로지` `스토어`만 둔다. 테넌트 이름은 사이드바 링크로 두지 않고, 전환은 목록으로 돌아간다. Breadcrumb는 테넌트 표시 이름을 쓴다. shadcn `Sidebar` + `Table` + `Dialog`.

온톨로지 화면은 도메인 이름만 다룬다. 스토어 라벨은 매핑 화면에서만 보인다. 테넌트 id의 정본은 URL `tenantId`다. Zustand에 복사하지 않는다.

## 폼 동작

온톨로지:

- 화면을 열면 그래프 캔버스가 메인이다. 엔티티는 노드, 관계는 끝점 화살표가 있는 방향 엣지다. 기본 맞춤은 zoom을 1 이하로 두고, 노드·관계 라벨은 바깥 UI와 같은 `text-sm`이다
- 노드·관계 클릭은 선택하고 상세를 Dialog 팝업으로 연다. 그래프 아래·옆 인스펙터는 두지 않는다. 팝업 제목은 `엔티티` 또는 `관계`이고, 객체 이름은 아래 이름 필드에만 둔다. 닫기·Esc·바깥 클릭은 팝업을 닫고 선택을 해제한다. 더블클릭은 팝업 이름 필드로 포커스한다. 팝업은 이름·값이 잘리지 않을 너비를 두고, 내용이 길면 안에서 스크롤한다
- 엔티티 추가는 탭 줄 오른쪽, 또는 빈 캔버스 버튼·더블클릭. 관계는 노드 핸들을 다른 노드로 끌어 `from`/`to`를 정하고 팝업에서 이름·속성을 편집한다
- 팝업 속성 행은 이름·타입·필수 체크·삭제를 한 줄에 둔다. 엔티티 행에는 `키` 체크를 더한다. 헤더 `이름` `타입` `필수`와 엔티티의 `키`는 아래 필드 열에 맞추고, 체크 옆에 `required`나 `id_keys`를 반복하지 않는다. 속성 삭제 버튼은 `삭제`다. 관계는 `from` → `to`로 보여 준다
- 엔티티 이름을 바꾸면 그 이름을 쓰던 관계 `from`/`to`도 같이 바꾼다
- 키보드·목록 편집용 `목록` 보기와 `YAML`을 보조로 둔다. 목록은 엔티티·관계 이름을 쭉 보여 주고, 항목을 누르면 그래프와 같은 상세 Dialog로 연다. 목록에 전체 편집 폼을 펼치지 않는다. 노드 위치는 저장하지 않는다
- 불러온 문서의 `ontology_version`을 보여 준다. `+patch`/`+minor`/`+major`로 올린다
- 저장 시 본문이 바뀌었으면 버전 필드가 이전과 달라야 한다. 클라이언트가 먼저 막고, 서버 `version_not_bumped`도 표시한다
- 속성 타입 select: `string` `int` `float` `bool` `date` `datetime`
- 엔티티 `id_keys`는 속성 행의 `키` 체크로 고른다. 키를 켜면 `required`를 강제한다. 속성 이름을 바꾸거나 속성을 지우면 `id_keys`도 같이 맞춘다
- 관계 `from`/`to`는 현재 엔티티만 고른다. 관계 속성도 편집한다
- `초안 검증`은 `POST /validate` `{ ontology }`다. `/validate`는 `version_not_bumped`를 보지 않고, coverage는 현재 스토어 핀과 비교한다. 문서 오류와 `coverage_miss`/`ontology_version_mismatch` 안내는 나눠 보여 준다
- YAML 가져오기는 확인 후 `PUT .../ontology.yaml`. `/validate`에 YAML 파서를 두지 않는다
- `Cmd/Ctrl+S`로 저장한다
- `issues[].path`를 누르면 해당 엔티티·관계를 선택하고 팝업 필드로 포커스한다

매핑:

- 왼쪽에는 테넌트 온톨로지의 엔티티·관계 목록을 두고, 각 항목에 이 스토어 매핑 여부(`매핑됨`/`미매핑`)를 표시한다. 항목을 누르면 오른쪽에서 그 타입의 스토어 라벨·타입과 `property_map`을 편집한다. 페이지를 열면 첫 엔티티를, 엔티티가 없으면 첫 관계를 연다. 검증 이슈를 누르면 해당 타입을 연다. 매핑 행을 따로 추가하지 않는다. 좁은 화면에서는 목록 다음에 편집 창을 둔다
- 스토어 라벨·타입이 비면 그 타입은 이 스토어에 매핑하지 않은 것으로 보고, 저장·검증 문서에서 뺀다. 부분 매핑을 허용한다
- `property_map`은 도메인 속성 → 스토어 속성 입력이다. 별도 `id_keys` 맵 UI는 없다. 빈 문자열은 키를 지운다
- 매핑한 엔티티의 도메인 `id_keys`가 `property_map`에 없으면 저장 전에 막는다
- 스냅샷에 없는 스토어 이름은 warning 배지로 보여 주고 저장은 허용한다
- 저장 성공 후 스토어 핀이 테넌트 버전과 같아졌는지 스토어 Query로 다시 읽는다
- `초안 검증`은 `{ mappings }`를 보낸다. 백엔드가 기존 매핑을 통째로 바꾸므로 SPA가 다른 스토어 매핑을 합쳐 보낸다. 매핑 문서 이슈와 핀/coverage 안내는 나눠 보여 준다
- 벡터 스토어(`pgvector`·`qdrant`)의 매핑 화면은 엔티티만 보여 준다
- `qdrant` 매핑 화면은 위에 `타입 구분 필드`와 `벡터 이름`을 두고, 엔티티에는 `store_label`과 `id_keys`만 입력받는다
- `pgvector` 매핑 화면은 위에 `벡터 컬럼`을 두고, 엔티티에는 `store_label`과 `id_keys`만 입력받는다

스토어 등록은 그래프 kind `neo4j`·`memgraph`·`puppygraph`·`hydradb`, 벡터 검색 kind `pgvector`·`qdrant`와 `connection`·`namespace`를 받는다. kind 목록은 `그래프`와 `벡터 검색`으로 묶는다. 테스트·로컬은 `memory`도 고를 수 있고, 그때 접속 정보는 보내지 않는다. 기본 kind는 `neo4j`다.

접속 입력란은 kind에 맞춘다. 필드는 [ARCHITECTURE.md](../ARCHITECTURE.md) §4.3을 따른다. `secret`은 비밀번호 입력란이고, `namespace` 라벨은 `데이터베이스`·`그래프`·`스키마`·`컬렉션`이다. 스토어 상세는 주소·사용자명·비밀 설정 여부·`namespace`를 보여 주고 `접속 수정` Dialog로 고친다. 수정에서 비밀을 비우면 기존 값을 유지한다. 선택 비밀은 지울 수 있다. 주소나 사용자명을 바꾸면 비밀을 다시 입력받는다. 대상이 바뀌고 매핑이 있으면 저장 후 매핑을 확인하라고 알린다. 벡터 스토어는 같은 Dialog에서 선택 임베딩 주소·모델·API 키를 받고 상세에 보여 준다. 주소와 모델을 모두 비우면 임베딩 설정을 두지 않는다.

ingest-spec 화면은 읽기 전용이다. 409는 매핑 조회·핀·required `property_map`으로 원인을 나눠 보여 준다. 핀 불일치는 `ontology_version_mismatch`이고, 매핑 없음과 required 미매핑은 `conflict`다.

삭제는 `Dialog`로 확인한다. 테넌트 삭제는 스토어·매핑이 함께 지워진다고 적는다.

## 데이터

Query 키:

- `['tenants']`
- `['tenant', tid]`
- `['ontology', tid]`
- `['stores', tid]`
- `['store', tid, sid]`
- `['schema', tid, sid]`
- `['mapping', tid, sid]`
- `['ingestSpec', tid, sid]`

`api/`는 GET 응답의 `revision`을 보관하고, 온톨로지 PUT과 기존 매핑 PUT에 `If-Match: "<revision>"`을 붙인다. 매핑이 아직 없으면 `If-Match`를 생략한다.

저장 성공 시 관련 키를 invalidate한다. 매핑 저장은 `['store', tid, sid]`, `['stores', tid]`, `['ingestSpec', tid, sid]`도 무효화한다.

412면 해당 Query를 다시 읽고 `loadedRevision`과 `serverDoc`을 분리한 뒤 다른 저장이 있었다고 표시한다. 서버 문서로 되돌릴지 묻고, 로컬 편집을 유지하면 `loadedRevision`을 그대로 두고 최신 `revision`으로 자동 재시도하지 않는다. 명시적 덮어쓰기 저장은 사용자 확인 후에만 허용한다.

오류 본문 `issues[]`:

- `severity=error`: 폼 상단 목록 + `path` 필드. API `path`는 `entities[0]`처럼 인덱스를 유지하고, 화면에는 `entities[Person]`처럼 엔티티·관계 이름으로 보여 준다. 클릭·포커스는 원래 인덱스를 쓴다
- `severity=warning`: 저장 성공 뒤에도 상단과 해당 필드에 남긴다

`/validate` 결과는 테넌트 홈 테이블에 `path`/`code`/`message`로 보여 준다. 매핑 이슈의 `entities[0]`/`relationships[0]`은 해당 매핑의 이름으로 바꿔 보여 준다.

온톨로지·매핑 편집은 문서 전체를 PUT한다. 부분 패치 API는 1차에 없다.

Zod는 이름 규칙, `id_keys`, from/to, 속성 타입을 클라이언트에서 먼저 검사한다. 최종 거부는 서버 검증이다.

## 상태

Zustand `workspace`:

- `sidebarOpen`
- `ontologyDirty`
- `mappingDirty`

dirty는 저장 전 이탈 경고(`useBlocker`, `beforeunload`)에만 쓴다. 편집 중 값은 폼 상태다. Query 캐시와 폼을 동시에 정본으로 두지 않는다.

## 오류·빈 상태

- 테넌트 없음: 생성 유도
- 스토어 없음: 등록 유도
- 스키마 없음: introspect 유도. 없어도 매핑 화면은 연다
- 매핑 없음: 매핑 편집 유도. 재핀 버튼은 이때만 보인다
- 백엔드 검증 실패: `issues`를 표시
- 핀 불일치: 홈과 스토어 화면에 매핑을 다시 저장하라고 표시
- 스냅샷에 없는 이름: warning. 저장 버튼은 유지

## 접근성

shadcn 기본 포커스·라벨을 유지한다. 아이콘만 있는 버튼에는 `aria-label`을 둔다. 삭제 Dialog와 온톨로지 상세 Dialog는 포커스를 가둔다. 검증 실패 필드는 `aria-invalid`와 `aria-describedby`로 오류 문구를 연결한다. `issues[].path` 목록을 누르면 해당 필드로 포커스를 옮긴다. 그래프만으로 편집이 어려운 경우를 위해 목록 보기를 유지하고, 목록 항목도 같은 Dialog로 연다.
