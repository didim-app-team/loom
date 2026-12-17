# dart — PLAN

Hydra 테넌트 `dart`에서 Open DART 샘플을 검증하는 계획.  
설계: [DESIGN.md](DESIGN.md). 수집 사용법: [data/README.md](../../data/README.md).  
루트 계약·일정 문서에는 이 작업을 펼치지 않는다.

## 결정

| 항목 | 내용 |
|------|------|
| 테넌트 | `dart`. `backend: hydra` |
| 온톨로지 | `ontology/pilot.yaml` `0.1.0` (`Person` · `Organization` · `WORKS_AT`) |
| 데이터 | Open DART 정형 JSON + 공시 원문. 한 Pipeline에서 처리 |
| Puppy | 별도 테넌트 `dart-puppy`. 이 catalog는 hydra 유지 |
| `demo` | M0–M4 파일럿 핀. DART 원천 계획은 `dart`에 둔다 |
| `backend: both` | 열지 않음. Hydra는 `dart`, Puppy는 `dart-puppy` |

## 범위

포함:

- `sources.yaml` 샘플 범위로 Open DART 수집 (`fetch-source`)
- 정형 API → ingest `fields` (규칙 추출)
- 공시 원문 → ingest `text` (LLM 스키마 추출)
- Hydra Stage1: ingest → extract → normalize → ER 밴드 → 관측
- MCP는 `dart` 핀으로 조회 (`tenant_id=dart` · `ontology_version=0.1.0` · `backend=hydra`)

제외:

- PuppyGraph / `puppy-postgres` 적재 (`dart-puppy` 일)
- Hydra `loom` 인덱스를 Puppy 원천으로 쓰기
- Canonical 확장(재무·Document·날짜 타입) — 필요해지면 ontology부터
- 과거 전 기간 대량 수집. 당일 공시 목록·원문은 [today-filings](../dart-puppy/docs/today-filings.md)
- `demo` 카탈로그를 DART 테넌트로 바꾸는 일

## 순서

1. 정형 샘플 유지 — `company` · `exctvSttus` → `Person`/`Organization`/`WORKS_AT` (`fields`)
2. 비정형 추가 — 오늘 `list.json`으로 `rcept_no`를 고르고 `document.xml` 원문을 `text`에 넣기. 상세: [../dart-puppy/docs/today-filings.md](../dart-puppy/docs/today-filings.md)
3. 추출 경로 C 확인 — 규칙은 `fields` 우선, 원문만 LLM, 실패는 `:PendingReview`
4. Argo Hydra DAG로 fetch → pre-er 연결 확인 (`/work/ingest.jsonl`)
5. 동일 핀 MCP 조회 (`search_entities` · `run_cypher`)

## 검증

- fixture는 `pipeline/tests/fixtures/opendart/` (합성 값). live dump는 `data/opendart/` (gitignore)
- `corp_code` · `stock_code` · `rcept_no`는 문자열, 앞자리 0 유지
- 키는 `env:DART_CRTFC_KEY` / Secret `loom-opendart`만. 산출물·로그에 키 금지
- Open DART `status`: `000` 사용, `013` 빈 결과, `020` 실패
- 성공: 샘플 1사에서 Organization·Person·WORKS_AT 후보가 나오고, 원문 `text`가 비어 있지 않은 ingest 행이 생긴다
- 당일 원문 성공 기준: [today-filings.md](../dart-puppy/docs/today-filings.md) «검증»

## 이후

Puppy 정형 조회는 [dart-puppy](../dart-puppy/PLAN.md).  
기업마스터는 `corpCode.xml` 파일이다. `company.json` 전수 호출은 하지 않는다. [dart-puppy/docs/corp-master.md](../dart-puppy/docs/corp-master.md).  
당일 목록·원문은 [dart-puppy/docs/today-filings.md](../dart-puppy/docs/today-filings.md).  
재무제표 일괄 테이블은 [dart-puppy/docs/fnltt-bulk.md](../dart-puppy/docs/fnltt-bulk.md).
