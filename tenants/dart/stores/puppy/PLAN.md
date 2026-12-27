# dart / store puppy — PLAN

테넌트 `dart` Open DART 정형을 `puppy-postgres` schema `dart`에 적재하는 계획.  
설계: [DESIGN.md](DESIGN.md). 세부: [docs/](docs/README.md).

## 결정

| 항목 | 내용 |
|------|------|
| 테넌트 | `dart` (`tenants/dart/ontology.yaml` SSOT) |
| 스토어 | `store_id: puppy`, `backend: puppy` |
| 원천 DB | `puppy-postgres` schema `dart` |
| 적재 | Pipeline이 정형 API·일괄파일 → 테이블 upsert. 그래프 DB 없음 |
| 공시 | `list.json` → `dart.filings`. `document.xml` ZIP 파싱 → `dart.filing_*` |

## 범위

포함:

- schema `dart` DDL (`organizations` · `persons` · `officer_of` · `corp_master` · `corp_profile` · `fs_*`)
- 정형 `company` · `exctvSttus` 적재 (`corp_code` 문자열, 샘플만)
- 기업마스터 `corpCode.xml` 파일 → `dart.corp_master` ([docs/corp-master.md](docs/corp-master.md))
- 기업개황 `company.json` → `dart.corp_profile` ([docs/corp-profile.md](docs/corp-profile.md))
- 재무정보 일괄다운로드 → `dart.fs_*` ([docs/fnltt-bulk.md](docs/fnltt-bulk.md))
- 지분공시 `majorstock` · `elestock` → `dart.major_stock` · `dart.exec_stock` ([docs/stake-filings.md](docs/stake-filings.md))
- 공시 목록 `list.json` → `dart.filings` ([docs/filings.md](docs/filings.md))
- 공시 ZIP 파싱 → `dart.filing_document` · `filing_section` · `filing_table` · `filing_cell` ([docs/zip-filings.md](docs/zip-filings.md))

제외:

- LLM 추출
- 일일 DAG의 DS002 회사별 API (`reports`는 수동)
- ER·임베딩·그래프 DB
- Hydra Active 이관 (M10)

## 순서

1. `puppy-postgres`에 schema `dart` 생성
2. `corpCode.xml` ZIP → `dart.corp_master` upsert
3. 샘플 `company` · `exctvSttus` → organizations/persons/officer_of
4. compiler puppy_schema + schema 배포
5. MCP exact / run_cypher (테넌트 핀; 페더레이션은 M8)
