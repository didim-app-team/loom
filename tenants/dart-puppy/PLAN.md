# dart-puppy — PLAN

Puppy 테넌트 `dart-puppy`에서 Open DART 정형을 `puppy-postgres` schema `dart`로 보고 조회하는 계획.  
설계: [DESIGN.md](DESIGN.md). Hydra DART: [../dart/PLAN.md](../dart/PLAN.md).  
세부 계획: [docs/](docs/README.md). 루트 계약·일정 문서에는 이 작업을 펼치지 않는다.

## 결정

| 항목 | 내용 |
|------|------|
| 테넌트 | `dart-puppy`. `backend: puppy` |
| Hydra | `dart`는 `backend: hydra` 유지. `both` 없음 |
| 온톨로지 | `ontology/pilot.yaml` `0.1.0` (`Person` · `Organization` · `WORKS_AT`) |
| 원천 DB | `puppy-postgres` schema `dart` (Hydra `aura-pg`/`loom`과 분리) |
| 적재 | Pipeline이 정형 API → 테이블 upsert. PuppyGraph는 읽기만 |
| MCP | `tenant_id=dart-puppy` 단독. Hydra `dart`와 교차 조회 없음 |

## 범위

포함:

- schema `dart` DDL (`organizations` · `persons` · `works_at` · `corp_master` · `corp_profile` · `fs_*`)
- 정형 `company` · `exctvSttus` 적재 (`corp_code` 문자열, 샘플만)
- 기업마스터 `corpCode.xml` 파일 → `dart.corp_master` ([docs/corp-master.md](docs/corp-master.md))
- 기업개황 `company.json` → `dart.corp_profile`. 하루 한도 안에서 여러 날 ([docs/corp-profile.md](docs/corp-profile.md))
- 재무정보 일괄다운로드 → `dart.fs_bs` · `fs_is` · `fs_cf` · `fs_sce` ([docs/fnltt-bulk.md](docs/fnltt-bulk.md))
- `catalog.yaml` JDBC `secret_ref` · mappings
- Puppy schema 배포 후 exact/그래프 조회

제외:

- 공시 원문 LLM 추출 (Hydra `dart`)
- ER·임베딩·`loom` 검색
- Hydra Active/`loom`을 Puppy 원천으로 복사
- `dart` catalog `backend`를 puppy로 변경

## 순서

1. `puppy-postgres`에 schema `dart` 생성
2. `corpCode.xml` ZIP → `dart.corp_master` upsert
3. `company.json` → `dart.corp_profile` (하루 상한, 남은 행은 다음 날)
4. 샘플 정형 fetch → `organizations` · `persons` · `works_at` upsert
5. 재무정보 일괄다운로드 → `fs_bs` · `fs_is` · `fs_cf` · `fs_sce` (분기마다 생성일자 갱신분)
6. compiler → Puppy schema 배포
7. Puppy에서 Organization·Person·WORKS_AT 조회

## 검증

- `ext_id`/`corp_code`가 문자열, 앞자리 0 유지
- Puppy schema가 `dart.*` 테이블을 가리킴
- catalog에 JDBC 비밀번호 없음
- 성공: 샘플 1사 Organization 행이 Puppy에서 조회된다
