# dart / store puppy docs

DART 세부 계획 문서. Puppy 스토어 범위는 [../PLAN.md](../PLAN.md), 테이블·catalog는 [../DESIGN.md](../DESIGN.md).  
Hydra 원문 수집은 동일 테넌트 `stores/hydra`가 실행한다. 구현 전에 여기 계획을 먼저 쌓는다.  
루트 `AGENTS.md` / `ARCHITECTURE.md` / `ROADMAP.md`에는 펼치지 않는다.

| 문서 | 내용 | 상태 |
|------|------|------|
| [corp-master.md](corp-master.md) | `corpCode.xml` 파일 → `dart.corp_master`. `company.json`은 건별 개황만 | 구현 · `loom-puppy-stage1-daily` 스케줄 |
| [corp-profile.md](corp-profile.md) | `company.json` → `dart.corp_profile`. 하루 한도 안에서 여러 날 | 구현 · `loom-puppy-stage1-daily` 스케줄 |
| [stake-filings.md](stake-filings.md) | 대량보유·임원 소유 보고 → `dart.major_stock` · `dart.exec_stock`. 상장사, 회사 1회 호출 | 구현 · `loom-puppy-stage1-daily` 스케줄 |
| [today-filings.md](today-filings.md) | 오늘 `list.json` → `document.xml` → Hydra Pipeline | 구현(`stores/hydra` H0~H4) |
| [filings.md](filings.md) | `list.json` → `dart.filings` | 구현 · `loom-puppy-stage1-daily` 스케줄 |
| [zip-filings.md](zip-filings.md) | `document.xml` ZIP 파싱 → `dart.filing_document` · `filing_section` · `filing_table` · `filing_cell` | 구현 · `loom-puppy-stage1-daily` 스케줄 |
| [reports.md](reports.md) | 정기보고 DS002 API. 수동 적재만, 일일 DAG 제외 | 구현 |
| [fnltt-bulk.md](fnltt-bulk.md) | 재무정보 일괄다운로드 → `dart.fs_bs` · `fs_is` · `fs_cf` · `fs_sce` | 구현 · `loom-puppy-stage1-daily` 스케줄 |
