# 공시 목록 → `dart.filings`

Open DART `list.json`을 `puppy-postgres` schema `dart`에 넣는다. ZIP 수신·파싱은 [zip-filings.md](zip-filings.md).

## 범위

- 기본 구간: 최근 7일 (`bgn_de`·`end_de`, Asia/Seoul)
- 키: `rcept_no` (14자리 문자열)
- 열: `corp_code` · `corp_name` · `stock_code` · `corp_cls` · `report_nm` · `flr_nm` · `rcept_dt` · `rm`
- 같은 `rcept_no`는 upsert

## 실행

```bash
.venv/bin/python -m pipeline.opendart.filings --apply-kubectl
```

Argo `filings` 스텝이 같은 CLI를 `--apply`로 호출한다.
