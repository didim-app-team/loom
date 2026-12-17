# puppy-dart-source — DESIGN

보류. 계획: [PLAN.md](PLAN.md).  
Puppy Stage1 구현: [pipeline/DESIGN.md](../../pipeline/DESIGN.md) «`backend: puppy`».  
이 폴더에는 `catalog.yaml`을 두지 않는다. 테넌트가 아니다.

## 역할

Open DART 정형을 PuppyGraph가 읽을 수 있는 **원천 테이블**로 준비하는 설계.  
PuppyGraph는 저장소가 아니다. 테이블이 먼저 있어야 catalog가 붙는다.

현재 `puppy-postgres`에는 M0a `modern` 시드만 있다. DART 테이블은 없다.

## 데이터 흐름 (착수 시)

```
Open DART 정형 API
  → Pipeline 적재
  → puppy-postgres 테이블 (예: organizations, executives)
  → catalog.yaml mappings
  → compiler puppy_schema.json
  → PuppyGraph schema 배포
  → MCP exact / run_cypher
```

Hydra 테넌트 `dart`의 fetch-source는 `ingest.jsonl`을 만든다.  
이 경로의 산출은 ingest가 아니라 **SQL 테이블**이다.

## 테이블 초안 (pilot 온톨로지)

파일럿 타입이 유지될 때의 최소 형태. 착수 시 컬럼을 확정한다.

| 테이블 | 대응 | 키 |
|--------|------|-----|
| `organizations` | `Organization` | `ext_id` = `corp_code` (text) |
| `persons` | `Person` | `ext_id` = `{corp_code}:{nm}:{birth_ym}` (text) |
| `works_at` | `WORKS_AT` | `person_ext_id`, `org_ext_id` |

재무·공시 목록 테이블은 온톨로지가 넓어진 뒤에 추가한다.  
원문 ZIP/XML은 이 DB에 넣지 않는다.

## catalog (착수 시)

`backend: puppy`. `sources[].type: postgresql`, `secret_ref`만.  
`mappings.entities` / `relationships`가 위 테이블·컬럼을 가리킨다.  
예 형태: [ARCHITECTURE.md](../../ARCHITECTURE.md) §3 Puppy catalog.

## 하지 않는 일

- `aura-pg` schema `loom`을 Puppy catalog로 연결
- Hydra Active를 Puppy 원천으로 복사해 이중 정본을 만들기
- Puppy Stage1에서 추출·ER·임베딩
- `dart` catalog의 `backend`를 puppy로 변경

## Commands

착수 전이라 실행 명령을 두지 않는다.  
Puppy schema 배포 명령은 [pipeline/DESIGN.md](../../pipeline/DESIGN.md) Commands의 Argo 항목을 본다.
