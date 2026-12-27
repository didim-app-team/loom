# 공시 ZIP 파싱 → `dart.filing_*`

`dart.filings`의 `rcept_no`로 `document.xml` ZIP을 받아 파싱하고 `puppy-postgres`에 넣는다. Hydra ingest는 쓰지 않는다.

## 흐름

```
dart.filings
  → document.xml ZIP (`/work/opendart/documents/{rcept_no}.zip`)
  → 본문 XML/HTML 파싱
  → dart.filing_document · dart.filing_section · dart.filing_table · dart.filing_cell
```

## 테이블

| 테이블 | 내용 | 키 |
|--------|------|-----|
| `dart.filing_zip` | ZIP 경로·크기·수신 시각 | `rcept_no` |
| `dart.filing_document` | 서식 코드·본문 텍스트·파싱 상태 | `rcept_no` |
| `dart.filing_section` | `ATOC="Y"` 섹션(없으면 본문 1개) | `rcept_no` · `section_no` |
| `dart.filing_table` | 원문 `TABLE` 한 개 | `rcept_no` · `table_no` |
| `dart.filing_cell` | 표 셀 원문. `acode`·`aunit`·`aunit_value`·span 유지 | `rcept_no` · `table_no` · `row_no` · `col_no` |

XML이 깨진 거래소 HTML은 기존 `parse_html_filing`으로 읽는다. 온톨로지 트리플(`filing_fact`)은 만들지 않는다. 재무·지분처럼 이미 있는 정형 테이블은 그대로 둔다.

하루 한도 기본 3000건. `020`이면 받은 ZIP까지 보존하고 멈춘다. 이미 `filing_document`가 있는 `rcept_no`는 건너뛴다.

## 실행

```bash
.venv/bin/python -m pipeline.opendart.filing_docs --download --apply-kubectl
.venv/bin/python -m pipeline.opendart.filing_docs --parse --apply-kubectl
```

Argo: `filings` → `documents` → `parse-filings`.
