# dart-puppy — DESIGN

Puppy 테넌트 `dart-puppy`. 계획: [PLAN.md](PLAN.md).  
Pipeline: [pipeline/DESIGN.md](../../pipeline/DESIGN.md). 계약: [ARCHITECTURE.md](../../ARCHITECTURE.md).

## 배치

| 파일 | 역할 |
|------|------|
| `catalog.yaml` | `tenant_id: dart-puppy`, `backend: puppy`, schema `dart` mappings |
| `sources.yaml` | Open DART 정형 수집 범위. compiler는 읽지 않음 |
| `PLAN.md` | 범위·순서·검증 |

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

Hydra `dart` fetch-source는 `ingest.jsonl`을 만든다. 이 테넌트 산출은 ingest가 아니라 SQL 테이블이다.

## 테이블

| 테이블 | 대응 | 키 |
|--------|------|-----|
| `dart.organizations` | `Organization` | `ext_id` = `corp_code` (text) |
| `dart.persons` | `Person` | `ext_id` = `{corp_code}:{nm}:{birth_ym}` (text) |
| `dart.works_at` | `WORKS_AT` | `person_ext_id`, `org_ext_id` |

원문 ZIP/XML은 이 schema에 넣지 않는다.

## catalog

`sources[].type: postgresql`, `secret_ref: env:PUPPY_PG`.  
JDBC 값은 배포 시 주입. `mappings` schema는 `dart`.

## Commands

```bash
# DDL + 정형 적재 (클러스터 puppy-postgres)
.venv/bin/python -m pipeline.dart_pg --tenant-id dart-puppy --from-fixtures pipeline/tests/fixtures/opendart --apply-kubectl

# Puppy schema 배포
.venv/bin/python -m pipeline.puppy_path --tenant-id dart-puppy

# 단위 테스트
.venv/bin/pytest pipeline/tests/test_dart_pg_load.py compiler/tests/test_dart_puppy_compile.py
```
