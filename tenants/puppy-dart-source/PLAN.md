# puppy-dart-source — PLAN

Puppy로 Open DART 정형 테이블을 조회할 때를 위한 **보류 계획**.  
지금은 테넌트를 열지 않는다. `catalog.yaml` 없음.  
Hydra DART 파일럿: [../dart/PLAN.md](../dart/PLAN.md). 설계: [DESIGN.md](DESIGN.md).

## 결정

| 항목 | 내용 |
|------|------|
| 상태 | 보류. `dart` Hydra 파일럿이 우선 |
| 테넌트 | 착수 시 새 `tenant_id` + `backend: puppy`. `dart`를 puppy로 바꾸지 않음 |
| 원천 | Open DART 정형 JSON → Postgres 테이블. PuppyGraph는 그 테이블을 읽기만 함 |
| 적재 주체 | Pipeline. HydraDB·`loom` 인덱스가 넣지 않음 |
| 대상 DB | `puppy-postgres` (Hydra `aura-pg`/`loom`과 분리) |

## 범위 (착수 시)

포함:

- 정형 API 수집 후 원천 테이블 upsert
- `catalog.yaml`에 JDBC `secret_ref` · `source_mapping`
- Puppy Stage1 schema/catalog 배포
- Puppy MCP exact/그래프 조회

제외:

- 공시 원문 LLM 추출 (Hydra 테넌트 일)
- ER·임베딩·`loom` 검색
- `dart`와 한 MCP에서 교차 조회
- `backend: both`

## 순서 (착수 시)

1. 온톨로지 핀 확인 (`pilot` 또는 이후 버전)
2. `puppy-postgres`에 DART 정형 테이블 DDL
3. fetch → 테이블 적재 (idempotent, `corp_code` 문자열)
4. `catalog.yaml` mappings 작성 → compiler → Puppy schema 배포
5. Puppy MCP로 Organization 등 exact 조회

## 검증 (착수 시)

- 테이블 행의 `corp_code`/`stock_code`가 문자열
- Puppy schema가 catalog 테이블을 가리킴
- Hydra `loom.nodes`를 Puppy catalog에 넣지 않음
- 키·JDBC 비밀번호는 secret만

## 착수 조건

- 정형 DART를 SQL/그래프로 조회해야 한다는 요구가 확정될 것
- `dart` Hydra 경로와 데이터를 섞지 않기로 유지할 것
