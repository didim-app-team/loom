# frontend — PRODUCTION_PLAN

`frontend/` SPA를 현재 M2/M4 MVP에서 [DESIGN.md](DESIGN.md)에 적힌 운영 콘솔 수준으로 끌어올리기 위한 작업 문서다.

- 컴포넌트 간 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md)
- SPA 내부 설계 정본은 [DESIGN.md](DESIGN.md)
- 전체 로드맵·미결정 항목은 [ROADMAP.md](../ROADMAP.md)
- 백엔드 검증 코드·API 정본은 [backend/src/api/mod.rs](../backend/src/api/mod.rs), [backend/src/domain/validate.rs](../backend/src/domain/validate.rs)

이 문서는 **왜 바꾸는지(현황 진단)**, **어디까지 바꾸는지(완료 기준)**, **어떻게 나눌지(WP0~WP4·WP6 및 TDD 체크리스트)**만 다룬다. 구현이 진행되면서 내부 구조나 명령이 바뀌면 [DESIGN.md](DESIGN.md)를 함께 갱신한다.

---

## 1. 목적과 범위 (Goal & Scope)

현재 `frontend/`는 M2/M4 단계의 기본 동작을 검증한 MVP 골격이다. 핵심 CRUD와 기본 매핑은 가능하지만, [DESIGN.md](DESIGN.md)에 적힌 기능 일부가 빠져 있고, 오류 매핑·충돌 해결·상태 피드백·테스트·번들 분할이 운영 기준에 미치지 못한다.

이번 트랙의 완료 범위는 DESIGN 누락 기능, `412` 충돌·미저장 이탈 보호, `issues[].path` 필드 하이라이트, 스냅샷 연동, MSW 통합 테스트다. 그래프 프리뷰는 읽기 전용 SVG+`dagre`로만 넣는다.

목표와 불변 경계:

1. **계약 준수**: [ARCHITECTURE.md](../ARCHITECTURE.md) §1~§2를 그대로 지킨다. 온톨로지 화면은 도메인 이름만 다루고, 스토어 라벨·속성은 매핑/스토어 화면에만 둔다. SPA는 질의 계획이나 그래프 DB 직접 접속을 하지 않는다.
2. **TDD 절차**: [AGENTS.md](../AGENTS.md) §2에 따라 모든 Work Package(WP)는 `코드 스켈레톤 → 테스트 코드 → 기능 구현` 순서로 진행한다.
3. **범위 제한**: 백엔드 API 계약 변경은 제외한다. 이미 구현된 `/api`와 `POST /api/tenants/{tid}/validate` dry-run만 쓴다. 첫 슬라이스 스토어 `kind`는 백엔드와 같이 `memory`만 등록한다.
4. **이번 트랙 밖**: MCP 탐색기(WP5), i18n, 다크 테마, Playwright E2E, SPA 정적 파일 서빙 방식. UI는 한국어 단일이다.

---

## 2. 현황 진단 — MVP 한계 감사 (Current State Audit)

코드 점검(`frontend/src/**`, `package.json`, `npm run lint`, `npm run build`) 기준 결함을 3개 축으로 정리했다.

### 2.1 계약·기능 누락 (`DESIGN.md` 및 `backend/src/api/mod.rs` 대비)

| 대상 파일 | 누락·결함 내용 |
|-----------|----------------|
| `src/routes/OntologyPage.tsx` | - 엔티티 **속성 삭제 불가**<br>- 관계 **`properties` 편집 UI 전무**<br>- 관계 `from`/`to`가 엔티티 `<Select>`가 아닌 자유 텍스트 `<Input>`<br>- `id_keys`가 uncontrolled `defaultValue` 쉼표 입력(해당 엔티티 속성으로 제한되지 않고 `required` 연동 없음)<br>- `form.formState.errors` 미렌더링(Zod 검증 실패 시 저장 버튼 무반응)<br>- 서버 `issues[]`가 `entities[0].properties[1].name` 경로별 필드 하이라이트 없이 상단 `<ul>` 덤프뿐<br>- `412 Precondition Failed` 시 사용자 확인 없이 `query.refetch()`로 미저장 변경 덮어씀<br>- `useWorkspace.ontologyDirty`가 이탈 차단(`useBlocker` / `beforeunload`)에 미연결<br>- YAML 파일 업로드/다운로드·복사·dry-run 검증 부재(버튼 텍스트 `" 보내기"` 앞 공백 오타 포함) |
| `src/routes/MappingPage.tsx` | - 엔티티/관계 매핑 행 **삭제 불가**<br>- 관계 **`property_map` 편집 UI 전무**<br>- 도메인 엔티티/관계 이름이 온톨로지 `<Select>`가 아닌 자유 텍스트 `<Input>`<br>- `['schema', tenantId, storeId]` 스냅샷을 조회하지 않아 관측된 라벨·타입·속성 제안 및 사전 `snapshot_name_missing` 경고 배지 없음<br>- 선택 속성을 입력했다가 지우면 `property_map`에 빈 문자열 `""`이 남아 전송되는 버그<br>- RHF+Zod(`mappingSchema`) 미사용(`useState` + `useEffect` `setDraft`로 `oxlint` `set-state-in-effect` 경고 발생)<br>- `mappingDirty` 및 `412` 충돌 처리 전무<br>- 로딩 중에도 `"매핑이 없습니다"` 오표시 |
| `src/routes/StorePage.tsx` | - [DESIGN.md](DESIGN.md)에 명시된 **스토어 삭제 버튼/다이얼로그 누락**<br>- `매핑 삭제`가 확인 다이얼로그 없이 즉시 삭제 실행<br>- 스냅샷 뷰어가 라벨 이름 한 줄 요약만 출력(`labels[].properties`, `key_candidates`, `relationship_types` 미표시)<br>- `ingest-spec`이 원시 `<pre>` JSON 덤프뿐이고 409 원인(매핑 없음 vs 핀 불일치 vs required 속성 미매핑) 구분·액션 CTA·복사/다운로드 없음<br>- mutation pending/error 상태 미표시 |
| `src/routes/StoresPage.tsx` | - 테넌트 `ontology_version` 대비 핀 불일치 상태 배지 없음. 등록은 첫 슬라이스와 같이 `kind: "memory"`만 받는다. 비-`memory` `kind`/`dsn_env` UI는 라이브 DB 선택 뒤로 미룬다 |
| `src/routes/TenantHomePage.tsx` | - 백엔드에 구현된 테넌트 이름 변경(`PUT /api/tenants/{tid}`) UI 누락<br>- 스토어 수·엔티티/관계 수·핀 불일치 요약 누락<br>- `/validate` 결과에 `severity` 배지·필터·이슈 위치 바로가기 없음(이슈 0건 시 빈 테이블 헤더 노출)<br>- 로딩 실패/404 시 `"불러오는 중…"` 영구 고착 |
| `src/routes/TenantsPage.tsx` | - `name` 필드 Zod 에러 미표시<br>- 검색/필터·pending 상태·삭제 오류 처리 누락 |
| 백엔드 미활용 기능 | - `POST /api/tenants/{tid}/validate`의 초안 dry-run(`{ ontology?, mappings? }`) UI 미연결 |

### 2.2 UX·시각 설계 한계

- `src/components/layout/AppShell.tsx` 상단 헤더가 모든 화면에서 `"온톨로지 편집"`으로 고정되어 있고 동적 Breadcrumb이 없다.
- `/` 및 `/t/:tenantId` 활성 상태가 하위 경로에서 함께 켜질 수 있다. 테넌트 링크는 `tenantId === t.id`로 켜지지만 `end`가 없다.
- `useWorkspace.sidebarOpen` 상태가 실제 `SidebarProvider`와 연결되지 않았다.
- 전 화면이 원시 `<Input>`/`<Button>` 세로 나열 위주다.
- 저장/오류 상태를 일반 `<p>` 텍스트로만 알린다.
- 온톨로지 읽기 전용 그래프 프리뷰가 없다.
- semver bump 도우미(`+patch`/`+minor`/`+major`) 및 `Cmd/Ctrl+S` 저장 단축키가 없다.
- 로딩 Skeleton, 에러 복구 Retry UI, 빈 상태 액션 가이드가 일관되지 않다.
- `index.html`의 `lang="en"` 및 고정 `<title>loom</title>`.

다크 테마 토글은 `.dark` 토큰이 있어도 이번 트랙 범위가 아니다.

### 2.3 엔지니어링·품질·운영 한계

- `Tenant`, `Store`, `OntologyDoc` 등 도메인 타입과 `fetch` 호출이 6개 라우트 파일에 중복 선언되어 있다(단일 `api/` 타입·쿼리 키 팩토리·훅 부재).
- `src/App.tsx`가 bare `new QueryClient()`를 사용해 4xx 오류도 불필요하게 재시도하며 전역 캐시·오류 정책이 없다.
- 라우트 단위 코드 스플리팅이 없어 `npm run build` 시 단일 `dist/assets/index-*.js`가 **661.19 kB**로 Vite 500 kB 경고가 발생한다.
- React `ErrorBoundary` 및 404 fallback 라우트가 없다.
- `npm run lint`에 현재 경고 **7건**이 방치되어 있다:
  - `src/schemas/ontology.ts`: `no-unused-vars` (`_`)
  - `src/components/ui/button.tsx`, `badge.tsx`, `sidebar.tsx`: `only-export-components`
  - `src/hooks/use-mobile.ts`, `src/routes/MappingPage.tsx`: `set-state-in-effect`
  - `src/routes/OntologyPage.tsx`: `incompatible-library` (`form.watch`)
- `package.json`에 미사용 `cn` 패키지가 섞여 있다.
- 테스트가 스키마 단위 테스트 2파일(총 4케이스)뿐이며, 컴포넌트·라우트 통합 테스트가 없다.
- `.github/workflows/ci.yml`이 아직 없다. [AGENTS.md](../AGENTS.md)가 가리키는 CI 파일을 WP6에서 만든다.

---

## 3. 완료 기준 (Definition of Done)

| 축 | 완료 기준 |
|----|-----------|
| **기능·정합성** | [DESIGN.md](DESIGN.md) 화면·폼 동작 충족. 첫 슬라이스 HTTP 중 SPA가 써야 하는 테넌트·온톨로지·스토어·매핑·ingest-spec·`/validate`를 UI가 호출한다. `issues[].path` 필드 하이라이트, `412`는 서버 문서로 되돌릴지 묻고, 미저장 이탈은 `useBlocker` + `beforeunload`로 막는다. 저장 전 dry-run `/validate` |
| **시각·UX** | 동적 Breadcrumb, 저장/오류 피드백, 전 화면 Loading / Error+Retry / Empty CTA, `Cmd/Ctrl+S`, 읽기 전용 온톨로지 그래프 프리뷰(SVG+`dagre`, lazy). UI 문구는 한국어 |
| **접근성(A11y)** | Dialog 포커스 트랩, `aria-invalid`/`aria-describedby`, 아이콘 버튼 `aria-label`. 색만으로 상태를 구분하지 않는다 |
| **성능·번들** | 라우트별 `React.lazy`로 Vite 500 kB chunk 경고 0건, TanStack Query 캐시·무효화 일관성 |
| **품질 게이트** | `tsc -b` 0 error, 앱 코드 `oxlint` 경고 0건, Vitest 단위 + MSW 라우트 통합 테스트, CI에서 lint·test·build |

shadcn 생성 파일의 `only-export-components`는 앱 코드를 고치지 않고 oxlint에서 생성 UI 경로를 허용할 수 있다.

---

## 4. 단계별 작업 계획 (Work Packages)

### WP0 — 기반 아키텍처·API 레이어·공통 UI 킷 정비

- **목표**: 중복 타입·요청 로직을 제거하고, Data Router·전역 오류 경계·공통 상태 컴포넌트·lint 기반을 세운다.
- **주요 변경 파일**:
  - `frontend/package.json`, `frontend/index.html`
  - `frontend/src/api/{types.ts,client.ts,queryKeys.ts,endpoints.ts,queries.ts}`
  - `frontend/src/lib/{issuePath.ts,semver.ts,propertyMap.ts,useDocumentTitle.ts}`
  - `frontend/src/components/common/{PageHeader.tsx,AsyncState.tsx,ConfirmDialog.tsx,IssueList.tsx,ConflictDialog.tsx,UnsavedChangesGuard.tsx,ErrorBoundary.tsx}`
  - `frontend/src/components/ui/*` (필요한 shadcn만)
  - `frontend/src/test/{setup.ts,handlers.ts,render.tsx}`
  - `frontend/src/routes/NotFoundPage.tsx`
  - `frontend/src/App.tsx`, `frontend/src/hooks/use-mobile.ts`
- **세부 작업**:
  - `src/api/` 통합: `types.ts`, `queryKeys.ts`, `endpoints.ts`, `queries.ts`(Query/Mutation 훅 + 무효화 규칙).
  - `QueryClient` 기본 정책: 4xx `ApiError` 재시도 비활성, 네트워크/5xx만 제한 재시도, 합리적 `staleTime`.
  - `BrowserRouter` → `createBrowserRouter` (Data Router). `useBlocker`는 Data Router에서만 동작한다.
  - 루트 `ErrorBoundary`, 라우트 `errorElement`, `NotFoundPage` (`*`), 라우트 `React.lazy` + `Suspense`. (Vite 8/Rolldown 환경이므로 추가 청크 튜닝이 필요하면 `rollupOptions.manualChunks`가 아닌 `build.rolldownOptions.output.codeSplitting`을 사용한다.)
  - `index.html`을 `lang="ko"`로 바꾸고 `useDocumentTitle`로 라우트별 제목을 갱신한다. i18n·테마 토글은 넣지 않는다.
  - shadcn/ui는 이번 화면에 필요한 것만 추가한다: `alert`, `breadcrumb`, `tabs`, `sonner`(토스트 알림 확정). 미사용 `cn` 의존성 제거.
  - 테스트 하네스 선행 구축: `msw`와 `@testing-library/user-event`를 WP0에 설치하고 `src/test/{setup.ts,handlers.ts,render.tsx}`를 구성해 WP1~WP4가 처음부터 MSW 기반으로 TDD를 진행할 수 있게 한다.
  - 공통 패턴 컴포넌트:
    - `PageHeader`: 제목·설명·배지·액션 슬롯
    - `AsyncState`: Skeleton / Error+Retry / Empty CTA
    - `ConfirmDialog`: pending 비활성화·mutation 오류 인라인 표시
    - `IssueList` + `issuePath`: 서버 `issues[].path` 파싱 및 폼 필드 포커스
    - `ConflictDialog`: `412` 발생 시 폼에 바인딩된 `loadedRevision`과 재조회한 최신 `serverDoc`을 분리해 응답 전에 `form.reset()`이 로컬 편집을 덮어쓰지 않도록 한다. 다른 저장이 있었다고 알린 뒤 **서버 문서로 되돌릴지** 묻는다. 사용자가 "로컬 편집 유지"를 고르면 `loadedRevision`을 그대로 유지(자동 재시도 없음)하고 최신 서버 revision 충돌 배너를 남겨 초안을 확인·복사할 수 있게 하며, 이후 진행은 "서버 문서로 되돌리기" 또는 사용자 확인이 동반된 명시적 "최신 서버 버전 덮어쓰기 저장"으로만 허용한다
    - `UnsavedChangesGuard`: `useBlocker` + `beforeunload`
  - `oxlint` 경고 정리 순서: WP0에서는 `src/schemas/ontology.ts`(`no-unused-vars`)와 `src/hooks/use-mobile.ts`(`set-state-in-effect`) 경고를 해소하고 생성 UI 파일(`src/components/ui/*`)의 `only-export-components`는 설정으로 분리한다. `OntologyPage.tsx`(`form.watch`)는 WP2, `MappingPage.tsx`(`set-state-in-effect`)는 WP4에서 해소해 WP4 완료 시점부터 앱 코드 전체에 `--deny-warnings`를 적용한다.
- **TDD 테스트 항목**:
  - `issuePath`: `entities[0].properties[1].name`, `entities[0].property_map.ext_id`, `relationships[2].from`, `stores.store_a.ontology_version`
  - `semver`: `+patch`, `+minor`, `+major` 및 비표준 버전 fallback
  - `api/client`: `If-Match` 헤더 부착/생략, `ApiError`(400 `issues`, 409, 412, 비-JSON 오류)
  - `ConfirmDialog` / `ConflictDialog` / `AsyncState`: 상태 전환, `loadedRevision` 보존, 포커스/ARIA
- **완료 기준(DoD)**: WP0에서 수정한 모듈 및 `ontology.ts`/`use-mobile.ts` lint 경고 0건, `tsc -b` 0 error, `npm run build` 라우트 청크 분리, WP0 MSW 테스트 하네스 및 단위/컴포넌트 테스트 통과.

---

### WP1 — 앱 셸·내비게이션·테넌트 워크스페이스 (`AppShell`, `TenantsPage`, `TenantHomePage`)

- **목표**: 내비게이션 정합성을 바로잡고, 테넌트 목록/홈에서 운영에 필요한 상태를 보여 준다.
- **주요 변경 파일**:
  - `frontend/src/components/layout/AppShell.tsx`
  - `frontend/src/routes/TenantsPage.tsx`
  - `frontend/src/routes/TenantHomePage.tsx`
- **세부 작업**:
  - `AppShell`:
    - `useWorkspace.sidebarOpen`을 `SidebarProvider`의 `open`/`onOpenChange`와 연동
    - 헤더에 현재 경로 기반 동적 `Breadcrumb` 표시(고정 `"온톨로지 편집"` 제거)
    - `/` 및 `/t/:tenantId` 링크에 `end` 추가
    - 온톨로지/매핑 dirty 인디케이터
  - `TenantsPage`:
    - 검색 필터(id/name)
    - 테넌트 생성 시 `id`/`name` Zod 오류를 모두 표시
    - 테이블에 `id`, `name`, `ontology_version`, `revision`, 삭제(`ConfirmDialog`, pending/error)
  - `TenantHomePage`:
    - `['tenant', tid]`, `['ontology', tid]`, `['stores', tid]` 3개 Query를 함께 조회하고 부분 실패를 격리해 표시한다
    - `ontology_version`/`revision`, 엔티티·관계 수, 스토어 수, 핀 불일치 배너(해당 스토어 바로가기)
    - 테넌트 이름 수정(`PUT /api/tenants/{tid}`)
    - `/validate`: `all` | `error` | `warning` 필터, `severity` 배지, 이슈 클릭 시 `/ontology` 또는 `/stores/:sid/mapping` 이동, 이슈 0건이면 성공 표시
    - 로딩 실패/404 시 `AsyncState`
- **TDD 테스트 항목**:
  - `AppShell`: 하위 경로 활성 오표시 방지, 동적 Breadcrumb, dirty 배지
  - `TenantsPage`: 빈 목록, 검색 필터, `id`/`name` Zod 오류, 생성 성공, 삭제 취소/확인/서버 오류
  - `TenantHomePage`: 404, 이름 수정 저장, `/validate` 0건 vs error/warning 필터 및 바로가기
- **완료 기준(DoD)**: 테넌트 API UI 동작, 로딩/빈/오류 상태 검증.

---

### WP2 — 온톨로지 에디터 (`OntologyPage`)

- **목표**: DESIGN에 있는 엔티티/속성/관계/관계 속성/YAML과 충돌·검증·이탈 보호를 완성한다.
- **주요 변경 파일**:
  - `frontend/src/routes/OntologyPage.tsx`
  - `frontend/src/components/ontology/{EntityEditor.tsx,RelationshipEditor.tsx,OntologyGraphPreview.tsx,YamlPanel.tsx}`
- **세부 작업**:
  - 탭: `엔티티` · `관계` · `그래프 보기` · `YAML`
  - 상단 액션: `ontology_version` + semver bump(`+patch`, `+minor`, `+major`), 본문 변경 배지, `초안 검증`(`POST /validate` `{ ontology }`), `되돌리기`, `저장`(`Cmd/Ctrl+S`)
    - *백엔드 동작 주의*: `POST /validate`는 `version_not_bumped`를 검사하지 않으며, 새 버전 초안의 `validate_coverage`를 **현재 DB 스토어 핀**과 비교해 `coverage_miss`를 함께 돌려준다. 따라서 클라이언트 `version_not_bumped` 검사를 병행하고, 결과 화면에서 문서 자체 검증 오류와 저장 후 스토어 핀/커버리지 동기화 안내(`coverage_miss`, `ontology_version_mismatch`)를 분리 표시한다
  - `EntityEditor`:
    - 엔티티 추가/삭제(관계 `from`/`to`에서 참조 중이면 경고)
    - 속성 추가·**삭제**, 타입 `<Select>`, `required` 토글
    - `id_keys`를 해당 엔티티 속성 멀티셀렉트로 제한하고 `required: true`를 강제
    - Zod 오류 인라인 + 서버 `issues[]` 경로 하이라이트(`useWatch`로 `oxlint` `incompatible-library` 경고 해소)
  - `RelationshipEditor`:
    - `from`/`to`를 현재 엔티티 `<Select>`로 강제
    - 관계 `properties` 추가/삭제/타입/required
  - `OntologyGraphPreview` (lazy chunk):
    - 읽기 전용 SVG. 레이아웃은 `@dagrejs/dagre`
    - 엔티티 노드와 방향성 관계 엣지. 클릭 시 해당 편집 항목으로 이동
    - `@xyflow/react`는 쓰지 않는다
  - `YamlPanel`:
    - `"보내기"` 오타 수정, `.yaml` 다운로드·업로드, 클립보드 복사
    - 현재 `POST /validate`는 JSON만 받고 §5에 별도 YAML 파서를 두지 않으므로, 가져오기는 확인 다이얼로그 후 `PUT /api/tenants/{tid}/ontology.yaml`을 직접 호출한다(검증 실패 시 서버가 DB를 변경하지 않고 `400 validation_failed` + `issues[]`를 반환). 반환된 `issues[]`를 `YamlPanel` 인라인에 표시한다
  - `412`는 `loadedRevision`과 `serverDoc`을 분리한 `ConflictDialog`, 미저장 변경은 `UnsavedChangesGuard`
- **TDD 테스트 항목**:
  - 속성 추가/삭제, `id_keys` 멀티셀렉트 및 `required` 강제
  - 관계 `from`/`to` 선택 및 관계 속성 추가/삭제
  - 본문 변경 시 버전 bump 미수행 차단 + `+patch` 후 저장 성공
  - `초안 검증` 시 문서 오류와 `coverage_miss`/핀 동기화 안내 분리 표시
  - Zod 오류 인라인 및 서버 `issues[].path` 하이라이트
  - `OntologyGraphPreview`: 빈 온톨로지, 고립 엔티티, 자기 참조 관계(`Person → Person`)
  - `412`에서 서버 문서로 되돌리기 / 로컬 편집 유지(`loadedRevision` 유지, 충돌 배너) / 명시적 덮어쓰기 저장
  - 미저장 라우트 이동 차단
  - YAML 가져오기 `400 issues[]` 인라인 표시 및 성공
- **완료 기준(DoD)**: 온톨로지 DESIGN 제약 UI 반영, `OntologyPage` lint 경고 0건, 그래프 프리뷰 lazy chunk, 통합 테스트 통과.

---

### WP3 — 스토어 관리·스냅샷 탐색·Ingest-Spec (`StoresPage`, `StorePage`)

- **목표**: 스토어 등록/삭제/재핀을 완성하고, 스냅샷과 ingest-spec을 구조화한다.
- **주요 변경 파일**:
  - `frontend/src/routes/StoresPage.tsx`
  - `frontend/src/routes/StorePage.tsx`
  - `frontend/src/components/store/{CreateStoreDialog.tsx,SchemaExplorer.tsx,IngestSpecViewer.tsx}`
- **세부 작업**:
  - `StoresPage`:
    - `CreateStoreDialog`: RHF+Zod로 `id` 검증. `kind`는 `memory`로 고정하고 `dsn_env`는 보내지 않는다
    - 목록에 핀 일치/불일치 배지, 상세/매핑/삭제
  - `StorePage`:
    - 핀 불일치 경고, `Introspect`(pending/오류), `매핑 편집`, `재핀`(매핑 없을 때만), `매핑 삭제`(`ConfirmDialog`), **스토어 삭제(`ConfirmDialog` + `/stores` 이동)**
    - `SchemaExplorer`: `labels` 속성·`key_candidates`, `relationship_types`. 스냅샷 미실행(404)과 빈 스냅샷을 구분
    - `IngestSpecViewer`: JSON 뷰(복사). 백엔드 `get_ingest_spec`은 "매핑 없음"과 "`required` 속성 미매핑" 모두 동일한 `409 conflict`로 응답하며 누락 속성 목록(`issues`)을 내려주지 않는다. 영문 `message` 문자열에 의존하지 않고, `StorePage`가 조회한 `mapping`·`store`·`tenant`·`ontology` 쿼리 상태로 3가지 원인(매핑 없음 / `store.ontology_version !== tenant.ontology_version` / `ontology`의 `required: true` 중 `mapping.property_map`에 없는 속성)을 결정적으로 분기해 누락 속성 목록과 매핑 편집 링크를 보여 준다
- **TDD 테스트 항목**:
  - `CreateStoreDialog`: `memory` 등록, 잘못된 `id` 거부
  - `StoresPage`: 핀 불일치 배지, 삭제 확인/취소
  - `StorePage`: `Introspect` pending/성공/오류, 재핀/매핑 삭제 노출, 스토어 삭제 후 `/stores` 이동
  - `SchemaExplorer`: 미실행 vs 빈 스냅샷 vs 정상 관측
  - `IngestSpecViewer`: 정상 JSON + 409 원인 분기
- **완료 기준(DoD)**: 스토어 삭제, 매핑 삭제 확인, 스냅샷 상세, ingest-spec 409 분기, 통합 테스트 통과.

---

### WP4 — 매핑 워크벤치 (`MappingPage`)

- **목표**: RHF+Zod로 일원화하고, 스냅샷 제안·관계 속성 매핑·경고 지속 표시를 갖춘다.
- **주요 변경 파일**:
  - `frontend/src/routes/MappingPage.tsx`
  - `frontend/src/components/mapping/{EntityMappingCard.tsx,RelationshipMappingCard.tsx}`
  - `frontend/src/schemas/mapping.ts`
- **세부 작업**:
  - RHF + Zod(`mappingSchema`) 전환. `useEffect` `setDraft` 제거
  - `mappingDirty` + `UnsavedChangesGuard` + `loadedRevision`/`serverDoc` 분리형 `412` `ConflictDialog`
  - `['schema', tenantId, storeId]` 조회:
    - 스냅샷 라벨·타입·속성 제안
    - 저장 전 `snapshot_name_missing` 경고(저장은 허용)
  - 온톨로지에 있는 미매핑 엔티티/관계만 `<Select>`로 추가, 매핑 행 삭제
  - `id_keys` / `required` / optional 구분
  - 관계 `property_map` 편집
  - 빈 문자열이면 `property_map`에서 키를 제거하는 `sanitizePropertyMap`
  - 관계 양끝 엔티티 미매핑 시 경고
  - `초안 검증`(`POST /validate` `{ mappings }`) + `Cmd/Ctrl+S`
    - *백엔드 동작 주의*: 현재 [backend/src/api/mod.rs](../backend/src/api/mod.rs)의 `validate_tenant`는 `body.mappings` 전달 시 스토어별 병합 대신 기존 `stored_mappings`를 통째로 교체하며, 뒤처진 스토어 핀에 대해서도 `ontology_version_mismatch`/`coverage_miss`를 반환한다. 따라서 `초안 검증` 결과에서는 매핑 문서 자체 이슈(`unknown_domain_name`, `missing_id_key`, `unmapped_endpoint`, `snapshot_name_missing`)를 필드에 강조하고, 스토어 핀/교차 스토어 커버리지 이슈는 저장 후·테넌트 수준 안내로 분리 표시한다. (백엔드 `validate_tenant` 스토어별 병합 수정은 이번 프론트엔드 트랙 밖 후속 과제로 기록한다.)
  - 저장 성공 후에도 `warning`을 남기고 `store`/`stores`/`ingestSpec` Query를 무효화
- **TDD 테스트 항목**:
  - `sanitizePropertyMap`: 빈 문자열 키 제거, 정상 매핑 유지
  - 로딩 중 `"매핑이 없습니다"` 오표시 방지, 미매핑 타입 선택, 행 삭제, 관계 속성 매핑
  - `snapshot_name_missing` warning 유지(저장 허용)
  - `초안 검증` 시 매핑 문서 이슈와 핀/교차 스토어 커버리지 안내 분리 표시
  - `id_keys` 누락 저장 차단, `412` 다이얼로그(`loadedRevision` 유지), 이탈 차단
- **완료 기준(DoD)**: `set-state-in-effect` 제거(앱 코드 전체 `oxlint --deny-warnings` 0건 달성), 스냅샷 연동·관계 속성 매핑·빈 문자열 버그 수정, 통합 테스트 통과.

---

### WP5 — MCP 탐색기 (이번 트랙 밖)

이번 트랙에 넣지 않는다. SPA MCP 클라이언트는 Streamable HTTP 헤더(`MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name`)와 `_meta`를 맞춰야 해서 별도 작업으로 둔다. 채택 시 [DESIGN.md](DESIGN.md)에 경로를 추가한다.

---

### WP6 — 테스트·접근성·번들·CI

- **목표**: WP0에서 구축한 MSW 하네스를 확장해 교차 라우트 회귀·접근성·번들·CI를 마감하고 문서를 맞춘다.
- **주요 변경 파일**:
  - `frontend/src/**/*.test.{ts,tsx}`
  - `frontend/src/test/{setup.ts,handlers.ts,render.tsx}` (WP0 생성분 확장)
  - `.github/workflows/ci.yml` (없으면 생성. 백엔드 `cargo test`와 프론트 `oxlint --deny-warnings`/test/build)
  - `frontend/DESIGN.md`
- **세부 작업**:
  - 단위 테스트 보강: `schemas/*`, `api/*`, `lib/*`
  - 교차 라우트 통합 테스트 회귀 점검: Vitest + Testing Library + `msw`. 6개 라우트의 정상/빈/로딩/오류/412/이탈 차단/스냅샷 경고/409
  - 접근성: Dialog 포커스, `aria-invalid`/`aria-describedby`, 아이콘 버튼 `aria-label`
  - `npm run build`(Vite 8/Rolldown) chunk 경고 0건
  - Playwright E2E는 이번 트랙 완료 조건이 아니다
  - [DESIGN.md](DESIGN.md) `## Commands`·화면·데이터·상태 갱신
- **완료 기준(DoD)**: 단위·MSW 통합 테스트 통과, CI에서 frontend `oxlint --deny-warnings`/test/build, Vite chunk 경고 0건, `DESIGN.md` 최신화.

---

## 5. 의존성 변경 계획 (Dependency Plan)

| 구분 | 패키지 | 용도 | 비고 |
|------|--------|------|------|
| 추가 (`dependencies`) | `sonner` | 저장/오류 피드백 토스트 | WP0 (확정) |
| 추가 (`dependencies`) | `@dagrejs/dagre` | 읽기 전용 그래프 레이아웃 | WP2 lazy chunk |
| 제거 (`dependencies`) | `cn` | 미사용 | `clsx` + `tailwind-merge`로 대체됨 |
| 추가 (`devDependencies`) | `msw` | 라우트 통합 테스트 | WP0 (선행 하네스) |
| 추가 (`devDependencies`) | `@testing-library/user-event` | 입력·키보드 | WP0 (선행 하네스) |
| 이번 트랙 밖 | `@xyflow/react`, `@playwright/test` | 그래프 편집기·E2E | 채택하지 않음 |

---

## 6. 실행 순서·의존성·진행 체크리스트

```mermaid
flowchart LR
  WP0["WP0 기반·API·공통UI"] --> WP1["WP1 셸·테넌트"]
  WP1 --> WP2["WP2 온톨로지 에디터"]
  WP1 --> WP3["WP3 스토어·스냅샷·Ingest"]
  WP2 --> WP4["WP4 매핑 워크벤치"]
  WP3 --> WP4
  WP4 --> WP6["WP6 테스트·A11y·CI"]
```

- [x] WP0 — 기반 아키텍처·API 레이어·공통 UI 킷 정비
- [x] WP1 — 앱 셸·내비게이션·테넌트 워크스페이스
- [x] WP2 — 온톨로지 에디터
- [x] WP3 — 스토어 관리·스냅샷 탐색·Ingest-Spec
- [x] WP4 — 매핑 워크벤치
- [x] WP6 — 테스트·접근성·번들·CI

WP5는 체크리스트에 넣지 않는다.

---

## 7. 결정 사항

구현 전에 아래를 확정했다.

1. **온톨로지 그래프 프리뷰**: 읽기 전용 커스텀 SVG + `@dagrejs/dagre`, lazy chunk. `@xyflow/react`는 쓰지 않는다.
2. **WP5 MCP 탐색기**: 이번 트랙에서 제외한다.
3. **UI 언어**: 한국어 단일. i18n 구조를 넣지 않는다.
4. **정적 파일 서빙**: [ROADMAP.md](../ROADMAP.md) 미결정으로 남긴다. 이번 SPA 작업은 Vite `/api`·`/mcp` 프록시를 전제로 한다.
5. **`412`**: [DESIGN.md](DESIGN.md)대로 폼의 `loadedRevision`과 재조회한 `serverDoc`을 분리해 서버 문서로 되돌릴지 묻는다. 되돌리지 않으면 로컬 편집과 `loadedRevision`을 유지하고 충돌 배너를 표시하며, 최신 `revision` 자동 재시도는 하지 않는다. 명시적 덮어쓰기 저장은 사용자 확인 후에만 허용한다.
6. **스토어 등록**: 첫 슬라이스는 `kind=memory`만. 비-memory `dsn_env` UI는 라이브 DB 선택 후.
