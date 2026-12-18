# data/

원천에서 받은 샘플·캐시. git에는 이 README만 두고, 실제 dump는 로컬에 둔다.  
테넌트 원천 계획은 `tenants/<id>/stores/<store_id>/sources.yaml`, 테스트용 최소 fixture는 `pipeline/tests/fixtures/<source>/`.  
dart Hydra 계획·설계: `tenants/dart/stores/hydra/PLAN.md` · `tenants/dart/stores/hydra/DESIGN.md`.  
dart Puppy 스토어 정형 PG 계획·설계: `tenants/dart/stores/puppy/PLAN.md` · `tenants/dart/stores/puppy/DESIGN.md`.  
세부 계획: `tenants/dart/stores/puppy/docs/`.

## 레이아웃

```
data/<source>/
  raw/            # API 원본 (JSON/XML/ZIP)
  reports/        # 원천 분석 보고서 (프로파일·후보·추출 명세, 로컬 전용)
  ingest.jsonl    # Pipeline ingest 입력 (한 줄 = source_id, text, fields)
```

원천이 늘면 `<source>`만 추가한다. 예: `data/opendart/`.

## git

커밋: `data/README.md`, `tenants/<id>/stores/<store_id>/sources.yaml`, `pipeline/tests/fixtures/<source>/`  
로컬만: `data/<source>/`, `.env`

## Open DART 샘플

인증키는 [Open DART](https://opendart.fss.or.kr/)에서 발급하고 `.env`에 둔다. 저장소에 키를 넣지 않는다.

```bash
# .env
DART_CRTFC_KEY=...   # 40자리
```

범위는 `tenants/dart/stores/hydra/sources.yaml` (`corp_codes`, `bsns_year`, `reprt_code`).  
기업마스터(`corpCode.xml` → `dart.corp_master`) 계획: `tenants/dart/stores/puppy/docs/corp-master.md`.  
기업개황(`company.json` → `dart.corp_profile`) 계획: `tenants/dart/stores/puppy/docs/corp-profile.md`.  
재무제표 일괄(`fnltt` ZIP/TXT → `dart.fs_*`) 계획: `tenants/dart/stores/puppy/docs/fnltt-bulk.md`.  
`corp_code`·`stock_code`는 문자열로 다루고 앞자리 0을 유지한다.  
전체 회사 목록은 `company.json`이 아니라 `corpCode.xml` ZIP으로 받는다. `company.json`은 `corp_code` 1곳 개황이다.

```bash
set -a && source .env && set +a
mkdir -p data/opendart/raw/company data/opendart/raw/exctv_sttus

# 기업개황
curl -sS -G "https://opendart.fss.or.kr/api/company.json" \
  --data-urlencode "crtfc_key=${DART_CRTFC_KEY}" \
  --data-urlencode "corp_code=00126380" \
  -o data/opendart/raw/company/00126380.json

# 임원 현황 (사업보고서)
curl -sS -G "https://opendart.fss.or.kr/api/exctvSttus.json" \
  --data-urlencode "crtfc_key=${DART_CRTFC_KEY}" \
  --data-urlencode "corp_code=00126380" \
  --data-urlencode "bsns_year=2025" \
  --data-urlencode "reprt_code=11011" \
  -o data/opendart/raw/exctv_sttus/00126380_2025_11011.json
```

`ingest.jsonl` 한 줄 형태 (fixture와 동일):

```json
{"source_id": "opendart:company:00126380", "text": "…", "fields": {"type": "Organization", "ext_id": "00126380", "name": "…"}}
```

- `Organization.ext_id` = `corp_code` (8자리 문자열)
- `Person.ext_id` = `{corp_code}:{nm}:{birth_ym}`
- `WORKS_AT`: Person → Organization

테스트 fixture는 실제 공시 덤프가 아니라 합성 값(`00100000` / 예시전자 / 홍길동)이다.  
공식 가이드: [기업개황](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019002), [임원 현황](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS002&apiId=2019010).

## 기업마스터 (`corpCode.xml`)

계획 정본: `tenants/dart/stores/puppy/docs/corp-master.md`.  
`company.json`을 회사마다 호출하지 않는다. ZIP 안 `CORPCODE.xml`이 전체 목록이다. dump는 gitignore.

```bash
set -a && source .env && set +a
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart --sources tenants/dart/stores/puppy/sources.yaml --corp-master --apply-kubectl
```

```
data/opendart/raw/corp_code/corpCode.zip
data/opendart/raw/corp_code/CORPCODE.xml
```

```bash
set -a && source .env && set +a
mkdir -p data/opendart/raw/corp_code
curl -sS -G "https://opendart.fss.or.kr/api/corpCode.xml" \
  --data-urlencode "crtfc_key=${DART_CRTFC_KEY}" \
  -o data/opendart/raw/corp_code/corpCode.zip
# 응답이 ZIP(PK)인지 확인. HTML/JSON이면 실패
```

가이드: [고유번호](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019018).

## 기업개황 (`company.json`)

계획 정본: `tenants/dart/stores/puppy/docs/corp-profile.md`.  
`corp_master`의 `corp_code`마다 `company.json`을 받아 `dart.corp_profile`에 넣는다. 하루 호출 한도가 있어 여러 날 이어 받는다. dump는 gitignore. 키는 dump에 넣지 않는다.

```bash
set -a && source .env && set +a
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart --sources tenants/dart/stores/puppy/sources.yaml --corp-profile --apply-kubectl
```

남은 행이 있으면 다음 날 같은 명령을 다시 실행한다.

## 오늘 공시 목록·원문

계획 정본: `tenants/dart/stores/puppy/docs/today-filings.md`. 아직 `fetch-source`에 연결되어 있지 않다.  
`list.json`으로 당일 `rcept_no`를 모으고, `document.xml` ZIP을 받아 Hydra ingest `text`로 넣는다.

```
data/opendart/raw/list/YYYYMMDD.json
data/opendart/raw/document/<rcept_no>/
```

```bash
set -a && source .env && set +a
TODAY=$(TZ=Asia/Seoul date +%Y%m%d)
mkdir -p data/opendart/raw/list data/opendart/raw/document

# 공시검색 (당일, 1페이지. 이후 page_no를 total_page까지)
curl -sS -G "https://opendart.fss.or.kr/api/list.json" \
  --data-urlencode "crtfc_key=${DART_CRTFC_KEY}" \
  --data-urlencode "bgn_de=${TODAY}" \
  --data-urlencode "end_de=${TODAY}" \
  --data-urlencode "last_reprt_at=N" \
  --data-urlencode "page_no=1" \
  --data-urlencode "page_count=100" \
  -o "data/opendart/raw/list/${TODAY}.json"

# 공시서류원본 — 목록의 rcept_no로 반복. 응답은 ZIP
# curl -sS -G "https://opendart.fss.or.kr/api/document.xml" \
#   --data-urlencode "crtfc_key=${DART_CRTFC_KEY}" \
#   --data-urlencode "rcept_no=<rcept_no>" \
#   -o "data/opendart/raw/document/<rcept_no>.zip"
```

원문 ingest 한 줄 형태 (계획):

```json
{"source_id": "opendart:document:<rcept_no>", "text": "…", "fields": {"corp_code": "00126380", "rcept_no": "<rcept_no>", "report_nm": "…"}}
```

가이드: [공시검색](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001), [공시서류원본파일](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019003).

## 재무정보 일괄다운로드

정본: `tenants/dart/stores/puppy/docs/fnltt-bulk.md`. 적재기: `.venv/bin/python -m pipeline.opendart.fnltt --years 2015-2026 --apply-kubectl` (dump가 있으면 재사용).  
[일괄다운로드](https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do) 목록에서 ZIP 파일명을 읽고, 재무상태표·손익계산서·현금흐름표·자본변동표를 받아 schema `dart` 테이블에 넣는다. Open API 키가 필요 없다. dump는 gitignore.

```
data/opendart/raw/fnltt/{bsns_year}/{FQ|HY|TQ|FY}/{BS|PL|CF|CE}/
```

```bash
mkdir -p data/opendart/raw/fnltt
# 목록 HTML (ZIP 파일명·생성일자)
curl -sS -c /tmp/dart.cj -b /tmp/dart.cj -L \
  "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do" -o /dev/null
curl -sS -c /tmp/dart.cj -b /tmp/dart.cj -L \
  "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/list.do" \
  -o data/opendart/raw/fnltt/list.html

# ZIP — list.do onclick 의 fl_nm. 브라우저 User-Agent 필요(기본 UA는 HTML 오류 페이지). 응답이 ZIP(PK)인지 확인
# curl -sS -A "Mozilla/5.0 ..." -e "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do" -c /tmp/dart.cj -b /tmp/dart.cj -L \
#   -o "data/opendart/raw/fnltt/2026/FQ/BS/2026_1Q_BS_<ts>.zip" \
#   "https://opendart.fss.or.kr/cmm/downloadFnlttZip.do?fl_nm=2026_1Q_BS_<ts>.zip"
```

TXT는 `cp949` 탭 구분. `종목코드`는 `[060310]` 형태이고, 비상장은 `[null]`이다.

## Pipeline / Argo

Hydra Stage1은 `fetch-source`가 먼저 `sources.yaml`을 읽어 `ingest.jsonl`을 만든다. 로컬:

```bash
.venv/bin/python -m pipeline.fetch_source --tenant-id dart --sources tenants/dart/stores/hydra/sources.yaml --out-dir data/opendart
```

클러스터에서는 같은 모듈이 PVC `/work`에 쓰고, 키는 Secret `loom-opendart`의 `crtfc_key`다.

```bash
kubectl -n loom create secret generic loom-opendart --from-literal=crtfc_key="$DART_CRTFC_KEY"
```

Open DART는 실패도 HTTP 200인 경우가 있어 본문 `status`를 본다. `013`은 빈 결과, `020`(호출 한도)은 실패로 둔다. Puppy 워크플로에는 이 수집 스텝이 없다.

