# dart / store puppy — DESIGN

테넌트 `dart` Puppy 스토어. 계획: [PLAN.md](PLAN.md).  
Pipeline: [pipeline/DESIGN.md](../../../../pipeline/DESIGN.md). 계약: [ARCHITECTURE.md](../../../../ARCHITECTURE.md).

## 배치

| 파일 | 역할 |
|------|------|
| `catalog.yaml` | `store_id: puppy`, `backend: puppy`, schema `dart` mappings · `hosts` |
| `sources.yaml` | Open DART 정형 수집 범위. compiler는 읽지 않음 |
| `fnltt-corp-alias.csv` | 재무제표 일괄의 비상장사 `corp_name` → `corp_code` 수동 매핑 ([docs/fnltt-bulk.md](docs/fnltt-bulk.md)) |
| `PLAN.md` | 범위·순서·검증 |
| `docs/` | 세부 계획. 목록은 [docs/README.md](docs/README.md) |
| `tenants/dart/ontology.yaml` | 테넌트 논리 정본 (SSOT) |

저장소(Hydra/PG) 데이터 모델·PK에서 `tenant_id` 컬럼/속성은 폐기하고 `store_id`로만 격리한다. 카탈로그 YAML의 `tenant_id`는 소속 표기용 메타데이터이며 생략 가능(있으면 디렉터리 `tenants/<id>`와 일치).

## 데이터 흐름

```
Open DART API · 일괄 ZIP/TXT
  → Pipeline upsert
  → puppy-postgres schema dart
```

공시 ZIP/`document.xml`은 원문 파일로 두고 1차 적재에서 파싱하지 않는다. 이 스토어 산출은 ingest가 아니라 SQL 테이블이다.

## 테이블

| 테이블 | 대응 | 키 |
|--------|------|-----|
| `dart.corp_master` | 기업마스터 (그래프 타입 아님; `organization_v`의 기준 행) | `corp_code` (text, 8자리) |
| `dart.corp_profile` | 기업개황 (그래프 타입 아님) | `corp_code` (text, 8자리) |
| `dart.fs_bs` | 재무상태표 (그래프 타입 아님) | 연도·보고서·연결/별도·종목·항목·결산기준일. 행 id `line_id` |
| `dart.fs_is` | 손익·포괄손익계산서 (그래프 타입 아님) | 위와 같음 |
| `dart.fs_cf` | 현금흐름표 (그래프 타입 아님) | 위와 같음 |
| `dart.fs_sce` | 자본변동표 (그래프 타입 아님) | 위 + 구성요소 |
| `dart.fs_bs_summary` · `fs_is_summary` · `fs_cf_summary` | 재무제표 1장 집계 materialized view (`BalanceSheet`·`IncomeStatement`·`CashFlow`, 관계 `REPORTS_*`) | `ext_id` = `corp_code\|bsns_year\|reprt_code\|fs_div` |
| `dart.fs_bs_line` · `fs_is_line` · `fs_cf_line` | 재무 1행 일반 view (`…Line`, 관계 `HAS_*_LINE`) | `ext_id` = `line_id` |
| `dart.major_stock` | 대량보유 상황보고 (그래프 타입 아님) | `rcept_no` · `corp_code` · `repror` |
| `dart.exec_stock` | 임원·주요주주 소유보고 (그래프 타입 아님) | 위와 같음 |
| `dart.stake_fetch` | 지분공시 호출 진행표 | `corp_code` · `api` |
| `dart.filings` | 공시 목록 `list.json` | `rcept_no` |
| `dart.filing_zip` | 공시 원문 ZIP 메타 | `rcept_no` |
| `dart.filing_document` | ZIP 파싱 본문·서식 | `rcept_no` |
| `dart.filing_section` | 원문 섹션 텍스트 | `rcept_no` · `section_no` |
| `dart.filing_table` | 원문 TABLE | `rcept_no` · `table_no` |
| `dart.filing_cell` | 표 셀 원문 (`acode`·span) | `rcept_no` · `table_no` · `row_no` · `col_no` |
| `dart.exctv` | 임원 현황 `exctvSttus` | `rcept_no` · `corp_code` · `nm` · `ofcps` |
| `dart.major_holder` | 최대주주 현황 `hyslrSttus` | `rcept_no` · `corp_code` · `nm` · `stock_knd` |
| `dart.audit_opinion` | 감사인·감사의견 | `rcept_no` · `corp_code` · `bsns_year` |
| `dart.other_corp_invest` | 타법인 출자 현황 | `rcept_no` · `corp_code` · `inv_prm` |
| `dart.report_fetch` | 정기보고 호출 진행표 | `corp_code` · `api` · `bsns_year` · `reprt_code` |
| `dart.organizations` · `persons` · `officer_of` | 샘플 로더 산출 (그래프 매핑 아님) | `ext_id` = `corp_code` / `{corp_code}:{nm}:{birth_ym}` |
| `dart.organization_v` · `person_v` · `officer_of_v` · `filing_v` · `holds_stake_v` · `person_holds_stake_v` · `stake_event_v` · `org_participates_v` · `person_participates_v` | `Organization` · `Person` · `OFFICER_OF` · `Filing`+`FILED_BY` · `HOLDS_STAKE` · `PERSON_HOLDS_STAKE` · `CorporateEvent`+`DISCLOSES` · `*_PARTICIPATES_IN` ([docs/graph-views.md](docs/graph-views.md)) | `Person.ext_id` = `{corp_code}:{공백 제거 이름}:` · Filing = `rcept_no` · 이벤트 = `지분변동\|rcept_no` |

공시 원문 ZIP은 파싱해 `dart.filing_*`에 넣는다 — [docs/zip-filings.md](docs/zip-filings.md). 목록은 [docs/filings.md](docs/filings.md).

## Commands (문서 예시)

`--sources` / `--ontology` / `--catalog` 생략 시 기본 =
`tenants/<tenant_id>/stores/<store_id>/…` 및 `tenants/<tenant_id>/ontology.yaml`
(`store_id` 기본 `puppy`).

```bash
.venv/bin/python -m pipeline.opendart.pg \
  --tenant-id dart \
  --from-fixtures pipeline/tests/fixtures/opendart \
  --apply-kubectl

.venv/bin/python -m pipeline.opendart.pg \
  --tenant-id dart \
  --corp-master --apply-kubectl

.venv/bin/python -m pipeline.opendart.pg \
  --tenant-id dart \
  --corp-profile --apply-kubectl

.venv/bin/python -m pipeline.opendart.fnltt --years 2015-2026 --apply-kubectl

.venv/bin/python -m pipeline.opendart.stake --apply-kubectl

.venv/bin/python -m pipeline.opendart.filings --apply-kubectl

.venv/bin/python -m pipeline.opendart.filing_docs --download --apply-kubectl

.venv/bin/python -m pipeline.opendart.filing_docs --parse --apply-kubectl
```
