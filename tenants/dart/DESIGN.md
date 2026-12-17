# dart — DESIGN

Hydra 테넌트 `dart`의 Open DART 배치. 계획: [PLAN.md](PLAN.md).  
컴포넌트 내부 구현은 [pipeline/DESIGN.md](../../pipeline/DESIGN.md). 계약은 [ARCHITECTURE.md](../../ARCHITECTURE.md).

## 배치

| 파일 | 역할 |
|------|------|
| `catalog.yaml` | `tenant_id: dart`, `backend: hydra`, `ontology_version: "0.1.0"` |
| `sources.yaml` | Hydra 수집 계획. compiler는 읽지 않음 |
| `PLAN.md` | 범위·순서·검증 |
| `ontology/pilot.yaml` | 논리 정본 (이 폴더에 두지 않음) |

`catalog.yaml`의 `sources`/`mappings`는 Puppy용이므로 hydra에서는 비워 둔다.  
`tenants/demo/`는 M0–M4 파일럿 catalog만 둔다.

## 원천

Open DART (`sources.yaml` `type: opendart`, `secret_ref: env:DART_CRTFC_KEY`).

| 구분 | API | ingest |
|------|-----|--------|
| 정형 | `company.json` | `fields.type=Organization`, `ext_id=corp_code`, `name=corp_name`. `corp_code` 건별. 전체 마스터는 [corpCode](../dart-puppy/docs/corp-master.md) |
| 정형 | `exctvSttus.json` | `Person` + `WORKS_AT`. `Person.ext_id={corp_code}:{nm}:{birth_ym}` |
| 목록 | `list.json` | 원문 대상 `rcept_no` 선정. 그 자체는 엔티티가 아님 |
| 비정형 | `document.xml` (ZIP) | 본문을 `text`에 넣고 `fields`는 회사 키 등 최소만 |

원문 ingest 한 줄 (계획):

- `source_id`: `opendart:document:{rcept_no}`
- `text`: ZIP에서 꺼낸 본문
- `fields`: `corp_code`, `rcept_no`, `report_nm`. Document 타입이 생기기 전에는 `fields.type`을 넣지 않음

현재 구현된 수집은 `company` · `exctvSttus`다. `list` · `document.xml`은 PLAN 2단계.  
당일 목록·원문: [../dart-puppy/docs/today-filings.md](../dart-puppy/docs/today-filings.md).  
수집 사용법(계획): [data/README.md](../../data/README.md) «오늘 공시 목록·원문».

샘플 기본값: `corp_codes: ["00126380"]`, `bsns_year: "2025"`, `reprt_code: "11011"`.

## 처리

```
fetch-source → ingest.jsonl → extract(규칙 fields, LLM text) → normalize
  → ER / pending → (수동 승격 후) Hydra Active MERGE
  → aura-pg schema loom 파생 인덱스
```

- 정본: HydraDB Active
- `loom` PG: 검색·ER 투영. Puppy 원천이 아님
- 규칙이 `fields`를 먼저 쓰고, `text`가 있을 때만 LLM
- LLM 결과는 Active 직행 금지

Argo: `loom-hydra-stage1` = `fetch-source → pre-er → embed-index → er-classify`.  
기본 `tenant_id=dart`. 작업 파일은 PVC `loom-stage1-work`의 `/work`.

## 식별

- `Organization.ext_id` = 8자리 `corp_code` 문자열
- `Person.ext_id` = `{corp_code}:{nm}:{birth_ym}` (DART에 사람 고유번호 없음)
- 이름만으로 Active 병합하지 않음

## 비범위

Puppy schema 배포, `puppy-postgres` 테이블 적재, Hydra↔Puppy 교차 조회.  
Puppy 원천은 [dart-puppy](../dart-puppy/DESIGN.md).

## Commands

```bash
# 로컬 수집
.venv/bin/python -m pipeline.fetch_source --tenant-id dart --out-dir data/opendart

# 단위 테스트
.venv/bin/pytest pipeline/tests/test_fetch_source.py pipeline/tests/test_opendart_sample_layout.py
```
