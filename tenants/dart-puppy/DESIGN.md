# dart-puppy — DESIGN

Puppy 테넌트 `dart-puppy`. 계획: [PLAN.md](PLAN.md).  
Pipeline: [pipeline/DESIGN.md](../../pipeline/DESIGN.md). 계약: [ARCHITECTURE.md](../../ARCHITECTURE.md).

## 배치

| 파일 | 역할 |
|------|------|
| `catalog.yaml` | `tenant_id: dart-puppy`, `backend: puppy`, schema `dart` mappings |
| `sources.yaml` | Open DART 정형 수집 범위. compiler는 읽지 않음 |
| `PLAN.md` | 범위·순서·검증 |
| `docs/` | 세부 계획. 목록은 [docs/README.md](docs/README.md) |

## 데이터 흐름

```
Open DART 정형 API
  → Pipeline upsert
  → puppy-postgres schema dart
  → catalog.yaml mappings
  → compiler puppy_schema.json
  → PuppyGraph schema 배포
  → exact / run_cypher
```

재무제표 일괄 ZIP/TXT도 같은 schema `dart` 테이블로 넣는다. Hydra `dart` fetch-source는 `ingest.jsonl`을 만든다. 이 테넌트 산출은 ingest가 아니라 SQL 테이블이다.

## 테이블

| 테이블 | 대응 | 키 |
|--------|------|-----|
| `dart.corp_master` | 기업마스터 (그래프 타입 아님) | `corp_code` (text, 8자리) |
| `dart.corp_profile` | 기업개황 (그래프 타입 아님) | `corp_code` (text, 8자리) |
| `dart.fs_bs` | 재무상태표 (그래프 타입 아님) | 연도·보고서·연결/별도·종목·항목·결산기준일 |
| `dart.fs_is` | 손익·포괄손익계산서 (그래프 타입 아님) | 위와 같음 |
| `dart.fs_cf` | 현금흐름표 (그래프 타입 아님) | 위와 같음 |
| `dart.fs_sce` | 자본변동표 (그래프 타입 아님) | 위 + 구성요소 |
| `dart.organizations` | `Organization` | `ext_id` = `corp_code` (text) |
| `dart.persons` | `Person` | `ext_id` = `{corp_code}:{nm}:{birth_ym}` (text) |
| `dart.works_at` | `WORKS_AT` | `person_ext_id`, `org_ext_id` |

`corp_master` 컬럼: `corp_code`, `corp_name`, `corp_eng_name`, `stock_code`, `modify_date`.  
원천은 `corpCode.xml` ZIP/`CORPCODE.xml` 한 파일. `company.json`은 `corp_code` 건별 개황이라 마스터 원천이 아니다. 계획 상세: [docs/corp-master.md](docs/corp-master.md).  
개황 컬럼·여러 날 적재: [docs/corp-profile.md](docs/corp-profile.md). catalog mappings에는 넣지 않는다.  
재무제표 4테이블 원천은 [재무정보 일괄다운로드](https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do) ZIP/TXT. 계획 상세: [docs/fnltt-bulk.md](docs/fnltt-bulk.md). catalog mappings에는 아직 넣지 않는다.  
공시 원문 ZIP/`document.xml`은 이 schema에 넣지 않는다. 원문은 Hydra `dart` ingest — [docs/today-filings.md](docs/today-filings.md). `CORPCODE.xml`만 마스터 테이블로 정규화한다.

## catalog

`sources[].type: postgresql`, `secret_ref: env:PUPPY_PG`.  
JDBC 값은 배포 시 주입. `mappings` schema는 `dart`.

## Commands

```bash
# DDL + 정형 적재 (클러스터 puppy-postgres)
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart-puppy --from-fixtures pipeline/tests/fixtures/opendart --apply-kubectl

# 고유번호 ZIP → dart.corp_master (스케줄 없음)
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart-puppy --corp-master --apply-kubectl

# 기업개황 → dart.corp_profile (하루 상한, 여러 날)
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart-puppy --corp-profile --apply-kubectl

# Puppy schema 배포
.venv/bin/python -m pipeline.puppy_path --tenant-id dart-puppy

# 단위 테스트
.venv/bin/pytest pipeline/tests/test_dart_pg_load.py pipeline/tests/test_dart_corp_master.py pipeline/tests/test_dart_corp_profile.py compiler/tests/test_dart_puppy_compile.py
```
