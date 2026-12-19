# dart / store puppy — PLAN

테넌트 `dart`의 **Puppy 스토어**에서 Open DART 정형을 `puppy-postgres` schema `dart`로 보고 조회하는 계획.  
설계: [DESIGN.md](DESIGN.md). Hydra 스토어: [../hydra/PLAN.md](../hydra/PLAN.md).  
세부 계획: [docs/](docs/README.md). 루트 계약·일정 문서에는 이 작업을 펼치지 않는다.

## 결정

| 항목 | 내용 |
|------|------|
| 테넌트 | `dart` (`tenants/dart/ontology.yaml` SSOT) |
| 스토어 | `store_id: puppy`, `backend: puppy` |
| Hydra | 동일 테넌트 `stores/hydra`. 교차 조인·다홉은 MCP M8 |
| 온톨로지 | `tenants/dart/ontology.yaml` `0.1.0` |
| 원천 DB | `puppy-postgres` schema `dart` (Hydra `aura-pg`/`loom`과 분리) |
| 적재 | Pipeline이 정형 API → 테이블 upsert. PuppyGraph는 읽기만 |
| MCP | 테넌트 `dart` 핀 (To-Be 페더레이션; As-Is는 스토어별 단일 백엔드일 수 있음) |

## 범위

포함:

- schema `dart` DDL (`organizations` · `persons` · `officer_of` · `corp_master` · `corp_profile` · `fs_*`)
- 정형 `company` · `exctvSttus` 적재 (`corp_code` 문자열, 샘플만)
- 기업마스터 `corpCode.xml` 파일 → `dart.corp_master` ([docs/corp-master.md](docs/corp-master.md))
- 기업개황 `company.json` → `dart.corp_profile` ([docs/corp-profile.md](docs/corp-profile.md))
- 재무정보 일괄다운로드 → `dart.fs_*` ([docs/fnltt-bulk.md](docs/fnltt-bulk.md))
- 지분공시 `majorstock` · `elestock` → `dart.major_stock` · `dart.exec_stock` ([docs/stake-filings.md](docs/stake-filings.md))
- `catalog.yaml` JDBC `secret_ref` · mappings · `hosts`
- Puppy schema 배포 후 exact/그래프 조회

제외:

- 공시 원문 LLM 추출 (`stores/hydra`)
- ER·임베딩·`loom` 검색
- Hydra Active/`loom`을 Puppy 원천으로 복사

## 순서

1. `puppy-postgres`에 schema `dart` 생성
2. `corpCode.xml` ZIP → `dart.corp_master` upsert
3. 샘플 `company` · `exctvSttus` → organizations/persons/officer_of
4. compiler puppy_schema + schema 배포
5. MCP exact / run_cypher (테넌트 핀; 페더레이션은 M8)
