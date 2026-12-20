# 오늘 공시 목록 → 원문 → Hydra Pipeline

당일 공시검색으로 `rcept_no`를 모으고, 공시서류원본을 받아 Hydra `dart` Pipeline에 태우는 계획.  
`fetch-source`의 `documents` 블록으로 구현됨([hydra/DESIGN.md](../../hydra/DESIGN.md)). Puppy 스토어(`puppy`)는 정형 테이블만 본다. 원문 추출은 Hydra 스토어(`hydra`) 일이다.

목록: [공시검색](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001)  
원문: [공시서류원본파일](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019003)  
Hydra 범위: [../../hydra/PLAN.md](../../hydra/PLAN.md)

## API

| 단계 | 호출 | 결과 |
|------|------|------|
| 목록 | `GET /api/list.json` | JSON. `list[].rcept_no` (14자리 문자열) |
| 원문 | `GET /api/document.xml?rcept_no=` | ZIP 바이너리 |

오늘 목록 (`Asia/Seoul` `YYYYMMDD`):

- `bgn_de` = `end_de` = 오늘. `end_de`를 비우면 가이드상 당일 조회.
- `corp_code` 없이 조회 가능. 기간은 오늘 하루라 3개월 제한에 걸리지 않음.
- `page_count=100`, `page_no`를 `total_page`까지.
- `last_reprt_at=N` — 정정 포함. 각 `rcept_no`가 별 문서.
- `pblntf_ty` 없음 = 전체 유형. 1차에서 유형을 자르지 않음.
- 목록 행의 `corp_code` · `stock_code` · `rcept_no`는 문자열. 앞자리 0 유지.

목록 응답에서 쓸 필드: `corp_code`, `corp_name`, `stock_code`, `report_nm`, `rcept_no`, `rcept_dt`, `flr_nm`, `rm`.  
목록 자체는 엔티티가 아니다. 원문 대상 선정용.

원문:

- ZIP을 풀어 본문 XML/HTML을 텍스트로 만든다.
- 가능하면 `{rcept_no}.xml` 멤버를 우선한다.
- dump: `data/opendart/raw/list/YYYYMMDD.json`, `data/opendart/raw/document/<rcept_no>/` (gitignore).

## Pipeline

실행 테넌트: `dart` (`backend: hydra`). Argo `loom-hydra-stage1`의 `fetch-source`가 `ingest.jsonl`을 만든다.

```
list.json (오늘) → rcept_no
  → document.xml ZIP
  → ingest 행: source_id, text, fields
  → pre-er (규칙은 fields, 원문 text는 LLM)
  → PendingReview / ER / 이후 Active
```

ingest 한 줄:

- `source_id`: `opendart:document:{rcept_no}`
- `text`: 원문 본문. 비어 있으면 그 행은 실패 또는 skip 후 기록
- `fields`: `corp_code`, `rcept_no`, `report_nm` 등 최소 키. Canonical에 Document 타입이 없으므로 원문 행에 억지 엔티티 타입을 넣지 않음
- 기존 정형 `company` · `exctvSttus` 행은 유지. 원문 행을 추가

규칙이 `fields`를 먼저 쓰고, `text`가 있을 때만 LLM. LLM 결과는 Active 직행 금지.

## 결정

| 항목 | 내용 |
|------|------|
| 날짜 | 실행일 당일. Cron이면 `0 2 * * *` UTC가 아니라 수집 시 Seoul 당일 |
| 범위 | 오늘 접수 전체. `corp_codes` 샘플 제한을 원문 경로에 적용하지 않음 |
| 한도 | `020`이면 중단. 받은 `rcept_no`까지는 보존 |
| 키 | `env:DART_CRTFC_KEY` / Secret `loom-opendart`만 |
| status | 목록 `000` 사용, `013` 빈 목록(그날 공시 없음), `020` 실패. 원문 ZIP이 아니면 본문 `status` |
| Puppy | 원문을 `puppy-postgres`에 넣지 않음 |

`list` · `document.xml`은 `sources.yaml` `documents` 블록이 있을 때 수집한다(H0).

## 순서

1. 오늘 `list.json` 전 페이지 수집 → `rcept_no` 목록
2. 각 `rcept_no`로 `document.xml` 수신·압축 해제
3. 원문을 ingest `text` 행으로 추가
4. Hydra `pre-er`에 `/work/ingest.jsonl`로 전달
5. 추출 실패는 `:PendingReview`

## 검증

- 목록 `rcept_dt`가 오늘
- `rcept_no` 14자리 문자열, 중복 없음
- 원문 ingest 행 `text`가 비어 있지 않음
- fixture는 합성 `list`/`document` 소수. live dump는 gitignore
- 성공: 오늘 목록 N건 중 원문을 받은 행이 Pipeline ingest에 들어간다

## 열어 둔 점

- 하루 공시가 많으면 `document.xml` 호출이 `020`에 닿을 수 있다. 그때 유형 필터(`pblntf_ty`)나 건수 상한을 둘지 구현 전에 정한다.
- 첨부 파일만 있고 본문이 없는 ZIP 처리.
