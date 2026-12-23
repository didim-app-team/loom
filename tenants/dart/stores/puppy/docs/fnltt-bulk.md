# 재무정보 일괄다운로드 → schema `dart` 재무제표 테이블

[재무정보 일괄다운로드](https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do)에서 연도별 1분기·반기·3분기·사업보고서의 **전체 기업** 재무제표를 받아 `puppy-postgres` schema `dart` 테이블에 넣는다.  
구현: `pipeline.opendart.fnltt` (로컬 `--apply-kubectl`). Puppy 범위: [../PLAN.md](../PLAN.md). 테이블 배치: [../DESIGN.md](../DESIGN.md).  
기업 키는 [corp-master.md](corp-master.md)의 `dart.corp_master`를 먼저 둔 뒤 붙인다.

대상 제표: **재무상태표 · 손익계산서 · 현금흐름표 · 자본변동표**.  
Open API `fnlttSinglAcntAll`은 회사 1곳씩이라 전체 기업 분기 적재에는 쓰지 않는다. 이 화면은 `crtfc_key`가 필요 없다.

## 출처

목록 HTML: `GET /disclosureinfo/fnltt/dwld/list.do` (`main.do`가 ajax로 채움).  
표 열: 사업연도 · 생성일자 · 보고서 · 재무상태표 · 손익계산서 · 현금흐름표 · 자본변동표.

다운로드 링크는 `download_ext002(사업연도, 보고서코드, 제표코드, ZIP파일명)`이고 실제 URL은:

```
GET https://opendart.fss.or.kr/cmm/downloadFnlttZip.do?fl_nm={ZIP파일명}
```

ZIP 파일명 예: `2026_1Q_BS_20261216074349.zip`. 타임스탬프가 바뀌므로 **매번 list.do에서 `fl_nm`을 읽는다**.  
기본 User-Agent(curl·urllib)로 받으면 HTTP 200 HTML 오류 페이지(`잠시후에 다시 이용해 주시기 바랍니다`)가 온다. 브라우저 User-Agent + `main.do` Referer + 목록과 같은 쿠키 세션으로 받는다. 본문이 ZIP(`PK`)이 아니면 실패로 둔다.  
2026-12-18 목록: 176 ZIP. 2015는 사업보고서만, 2026은 1Q·반기·3Q.

| list `docu_cd` | 보고서 | `reprt_code` |
|----------------|--------|--------------|
| `FQ` | 1분기보고서 | `11013` |
| `HY` | 반기보고서 | `11012` |
| `TQ` | 3분기보고서 | `11014` |
| `FY` | 사업보고서 | `11011` |

| list `role_cd` | 제표 | 테이블 |
|----------------|------|--------|
| `BS` | 재무상태표 | `dart.fs_bs` |
| `PL` | 손익계산서 | `dart.fs_is` |
| `CF` | 현금흐름표 | `dart.fs_cf` |
| `CE` | 자본변동표 | `dart.fs_sce` |

페이지 기준 제공 연도는 **2015–현재**. 당해 연도는 제출된 분기만 있고, 사업보고서는 다음 해에 올라온다.  
주의사항: IFRS XBRL로 제출한 상장(유가·코스닥) 및 주요 비상장(사업보고서 제출·IFRS) 재무제표. 제출 시점 기준. 이후 정정되면 수치가 바뀔 수 있다. 생성일자가 갱신 기준이다.

## ZIP · TXT

ZIP 안에 업종·연결 여부로 나뉜 TXT가 있다. 파일명 `_연결_`이면 연결(`CFS`), 없으면 별도(`OFS`).

| ZIP | 멤버 예 (2026 1분기) |
|-----|----------------------|
| `BS` | `…_01_재무상태표[_은행\|_보험\|_증권\|_금융기타][_연결]_YYYYMMDD.txt` |
| `PL` | `…_02_손익계산서[_연결]_…` **및** `…_03_포괄손익계산서[_업종][_연결]_…` |
| `CF` | `…_04_현금흐름표[_업종][_연결]_…` |
| `CE` | `…_05_자본변동표[_업종][_연결]_…` |

손익계산서 다운로드에는 포괄손익계산서가 같이 들어 있다. `dart.fs_is`에 `stmt_kind`(`재무제표종류`)로 구분해 모두 넣는다.

TXT 규칙:

- 인코딩 `cp949`, 구분자는 탭. ZIP 멤버 한글 파일명은 cp437→cp949로 되돌린다.
- 공통 앞열: `재무제표종류`, `종목코드`, `회사명`, `시장구분`, `업종`, `업종명`, `결산월`, `결산기준일`, `보고서종류`, `통화`, `항목코드`, `항목명`
- 금액 열 이름은 보고서·업종 파일마다 다르다. **파일 헤더 이름으로** 금액 열에 매핑한다(아래 표). 이름 없는 헤더 열은 버린다. 이름 없는 열에 값이 있거나, 규칙에 없는 헤더면 실패.
- `종목코드`는 `[060310]`처럼 대괄호. 벗겨서 6자리 **문자열**. 비상장·기타법인은 `[null]` → `stock_code` 빈 값.
- `항목명` 앞 공백은 계층 들여쓰기. 저장 시 trim. 비교·조회 키는 `항목코드`.
- 금액은 쉼표 문자열 또는 빈 값. 콤마를 지운 `numeric`만 저장한다(원문 문자열은 dump ZIP에 남음). 숫자가 아닌 값은 실패.
- 금액이 전부 빈 행(`[abstract]` 등 제목 행)은 넣지 않는다.
- 같은 회사·계정이 파일 안에서 완전 중복되는 행이 있다. 동일 행은 한 번만 넣는다.
- 셀 안 줄바꿈으로 한 레코드가 두 줄로 쪼개진 경우가 있다(2023 3Q CE 구성요소명). `종목코드` 칸이 `[…]`가 아닌 줄은 앞 레코드에 공백으로 붙인다.

헤더 → 금액 열 (헤더 trim 후):

| 헤더 | 열 |
|------|----|
| `전전기…` | `amt_bfefrmtrm` |
| `당기 … 3개월` | `amt_thstrm_3m` (`fs_is`) |
| 그 밖의 `당기…` (`당기`, `당기 1분기말`, `당기1분기`, `당기 1분기 누적`) | `amt_thstrm` |
| `전기 … 3개월` | `amt_frmtrm_3m` (`fs_is`) |
| `전기 … 누적`, `전기1분기`·`전기 반기` 등 `…말`로 끝나지 않는 분기 표기 | `amt_frmtrm_acc` (`fs_is`·`fs_cf`) |
| `전기`, `전기말` | `amt_frmtrm` |

테이블에 없는 열로 매핑되거나 한 파일에서 같은 열이 두 번 나오면 실패. 금융업 분기 파일(`당기 1분기말`, `전기말`, `전전기말`)은 원문대로 `amt_thstrm`·`amt_frmtrm`·`amt_bfefrmtrm`에 둔다.

관측한 금액 헤더 (2026-12-17 수신분):

| 제표 | 일반 업종 | 금융 등 일부 파일 |
|------|-----------|-------------------|
| BS 1분기 | `당기 1분기말`, `전기말`, `전전기말` | 동일 계열 `…말` |
| PL 1분기 | `당기 1분기 3개월`, `당기 1분기 누적`, `전기 1분기 3개월`, `전기 1분기 누적`, `전기`, `전전기` | 포괄손익 일부는 `당기 1분기말` 계열 |
| PL 반기 | `당기 반기 3개월` / `누적` … | `당기 반기말` 계열 |
| PL 사업 | `당기`, `전기`, `전전기` (사이 빈 헤더 있음) | 동일 |
| CF 1분기 | `당기1분기`, `전기1분기`, `전기`, `전전기` | `당기 1분기말` 계열 |
| CE 일반 | 헤더는 공통 12열만. 이후 열이 **자본 구성요소 행렬** | 은행 등은 BS처럼 `당기 1분기말` 계열 평면 |

자본변동표 일반 파일은 회사 블록마다 앞줄이 구성요소 코드·이름이고, 그다음 줄이 `항목코드`/`항목명` + 구성요소별 금액이다. 적재 시 긴 형식 `(항목, 구성요소, 금액)`으로 푼다. 평면 파일은 구성요소를 빈 값으로 두고 금액 열을 쓴다.

구성요소 헤더 블록: `항목코드`·`항목명`이 모두 빈 연속 행(2·4·6·8행 관측). 앞 절반은 구성요소 ID 계층, 뒤 절반은 이름 계층이다. 열마다 가장 깊은 비어 있지 않은 ID·이름을 `component_id`·`component_nm`으로 쓴다. 홀수 행 블록이면 실패. 금액이 빈 칸은 행을 만들지 않는다.  
평면 파일은 금액 칸마다 한 행이고 `amount_col`에 헤더명(`당기 1분기말` 등)을 둔다. 행렬 파일의 `amount_col`은 빈 값.

`결산월`이 `12`가 아닌 회사가 있다. `1분기보고서`라도 `결산기준일`은 회사 회계기간을 따른다. 분기 키는 달력 분기가 아니라 `(bsns_year, reprt_code, settle_dt)`다.

## 테이블

그래프 타입이 아니다. `catalog.yaml` mappings에 넣지 않는다. Canonical에 재무 타입이 생기기 전에는 Puppy `Organization`으로 올리지 않는다.

공통 키 열: `bsns_year`, `reprt_code`, `fs_div` (`CFS`/`OFS`), `stock_code`, `corp_name`, `stmt_kind`, `account_id`, `account_nm`, `settle_dt`(date), `currency`, `corp_code`(조인, 없으면 빈 값), `generated_on`(timestamp, ZIP 파일명 `_YYYYMMDDHHMMSS`), `source_file`(TXT 멤버명).

| 테이블 | 행 단위 | 금액 (`numeric`) |
|--------|---------|------|
| `dart.fs_bs` | 회사 × 연결/별도 × 항목 × 결산기준일 | `amt_thstrm`, `amt_frmtrm`, `amt_bfefrmtrm` |
| `dart.fs_is` | 위와 같음. 손익·포괄손익 | `amt_thstrm_3m`, `amt_thstrm`(누적), `amt_frmtrm_3m`, `amt_frmtrm_acc`, `amt_frmtrm`, `amt_bfefrmtrm` |
| `dart.fs_cf` | 위와 같음 | `amt_thstrm`, `amt_frmtrm_acc`, `amt_frmtrm`, `amt_bfefrmtrm` |
| `dart.fs_sce` | 회사 × 항목 × 구성요소 | `component_id`, `component_nm`, `amount_col`, `amount` |

인덱스: `(bsns_year, reprt_code, generated_on)`, `stock_code`, `corp_code`. PK 없음(원문에 같은 키·다른 값 행이 있을 수 있음).

행 id(재무 상세 노드 키, 온톨로지 0.4.0): `line_no`(int, TXT 멤버 안 순번, 중복 제거 후 1부터) · `line_id`(text, `{source_file}:{line_no}`, unique 인덱스). 계정명까지 넣은 자연 복합키도 겹치므로(2024 사업 손익 124,413행 중 671건) 순번이 필요하다. 새 적재는 파싱 시 붙이고, 이 열이 생기기 전 적재분은 `line_id IS NULL` 행만 `source_file`별 `ctid` 순으로 한 번 채운다(`corp_code` 채움과 무관).

## 집계 view (재무제표 1장)

materialized view `dart.fs_bs_summary` · `dart.fs_is_summary` · `dart.fs_cf_summary`. 행 = `(corp_code, bsns_year, reprt_code, fs_div)` 1장, `ext_id` = `corp_code|bsns_year|reprt_code|fs_div` (unique 인덱스 → `REFRESH … CONCURRENTLY`). `corp_code` 빈 행은 제외.

- 값은 상세 합산이 아니라 **보고된 계정 행의 `amt_thstrm` 그대로**(상세는 계층이라 합산하면 이중 계산). `settle_dt`는 `text`(ISO 날짜)로 낸다(PuppyGraph는 `date`를 Date로 읽어 온톨로지 `string`과 맞지 않는다). 금액 열은 `double precision`으로 낸다 — PuppyGraph는 정밀도 없는 `numeric`을 `String`으로 읽어 온톨로지 `float`(DOUBLE)과 맞지 않는다([PostgreSQL 타입 매핑](https://docs.puppygraph.com/connecting/connecting-to-postgresql/)).
- 한 장 안 같은 `account_id`가 여럿이면 `(source_file, line_no)` 첫 행 — 손익계산서(`02_`)가 포괄손익계산서(`03_`)보다 앞선다.
- 속성 ↔ `account_id` 표는 `pipeline.opendart.fnltt.SUMMARY_ACCOUNTS`가 정본. 근거(출현율·DART 주요계정): 로컬 보고서 `data/opendart/reports/opendart-db.md` §6.
- 갱신: 적재 끝(`corp_code` 채움 뒤)에 `REFRESH MATERIALIZED VIEW CONCURRENTLY`. `--views-only`는 다운로드 없이 열 추가·`line_id` 채움·집계 view 재생성(`DROP`+`CREATE`)·상세 view 생성만 한다.
- 검증: 자산총계 = 부채총계 + 자본총계 (2024 사업 99.4%) — 불일치는 원천 품질로 기록.

## 상세 view (재무 1행)

일반 view `dart.fs_bs_line` · `fs_is_line` · `fs_cf_line` (`corp_code <> ''`만). 열: `ext_id`(=`line_id`), `corp_code`, `bsns_year`, `reprt_code`, `fs_div`, `account_id`, `account_nm`, `amount`(=`amt_thstrm::float8`). 복사 없음(원본 `fs_*`를 읽음). 노드(상세)와 `HAS_*_LINE` 엣지의 원천을 겸한다 — 엣지 from = `(corp_code, bsns_year, reprt_code, fs_div)`(집계 노드의 복합 id), to = `ext_id`. 자본변동표(`fs_sce`)는 상세 view 없음.

## PuppyGraph 호환 (2026-12-20 라이브 시험)

materialized view를 노드·엣지 원천으로 받는다(`catalog`/`schema`/`table`에 view 이름). 집계 노드 id는 복합 4열(`corp_code`, `year`, `report_code`, `fs_div`) — 계산 열(`'a|b|c|d'`) 없이 `fs_*`의 기존 인덱스로 조회한다. id 열은 `attribute[]`에도 넣어야 속성으로 읽힌다. 라이브에서 Organization→집계→상세 3홉이 0.1~1초.

`corp_code`는 `stock_code`가 있을 때 `dart.corp_master.stock_code`로 붙인다(적재 시작 시 한 번 읽음). `[null]` 행은 `corp_name`만으로 마스터와 억지 매칭하지 않는다.

비상장(`stock_code` 빈 값)은 회사 확장 계정 접두어로 붙인다. `account_id`·`component_id`의 `entity{8자리}_…`에서 8자리가 `corp_code`다(2026-12-18 상장사 3,670쌍 전부 일치). 적재 후 SQL로 채운다:

1. 4테이블에서 `(bsns_year, reprt_code, corp_name)`별 접두어를 모은다. 한 키에 접두어가 둘 이상이거나 `corp_master`에 없으면 버린다.
2. 같은 슬라이스의 그 회사 모든 행에 `corp_code`를 채운다.
3. 접두어가 없는 슬라이스는, fnltt 전체에서 같은 `corp_name`이 단 하나의 `corp_code`로만 확인된 경우에 한해 채운다.

`stock_code`가 있으면 종목코드 기준, 비어 있는데 `corp_code`가 있으면 접두어 기준이다(별도 출처 열 없음).

접두어가 없는 비상장사는 수동 매핑 표 [../fnltt-corp-alias.csv](../fnltt-corp-alias.csv) (`corp_name,corp_code,evidence`)로 채운다. 접두어 규칙 뒤에, 아직 `stock_code`·`corp_code`가 모두 빈 행에만 `corp_name`이 같은 행에 적용한다. 행 추가 기준(2026-12-18, 36개사):

- `corp_master`에 같은 이름이 하나뿐이고, Open DART `company.json`의 업종(앞 3자리)·결산월이 원문 TXT와 같을 것.
- 동명이 둘이면 `list.json`으로 최근 정기보고서를 낸 쪽(야나두 `01157545`, 인벤테라 `01869710`).
- 사명 변경 회사는 변경 후 `corp_code` (오스템카디오→오스템바스큘라 2025-04, 평택에너지서비스→평택에너지앤파워 2024-12, 케이카캐피탈→케이지캐피탈 `01353051`, 하나에어로다이내믹스 `01025617`). `corp_master`에 구 이름이 없는 경우 웹·`company.json`으로 확인.

새 분기에 빈 이름이 생기면 같은 기준으로 표에 추가한다. 표에 없는 회사는 빈 값. `list.json` 제출사 자동 매칭은 하지 않는다.

같은 `(bsns_year, reprt_code, 제표)` 재적재는 한 트랜잭션에서 해당 슬라이스를 지우고 `COPY`로 다시 넣는다. 생성일자가 바뀐 정정을 반영하기 위함이다. 테이블에 같은 `(bsns_year, reprt_code, generated_on)`이 이미 있으면 그 ZIP은 건너뛴다(중단 후 이어받기).

## 분기 주기

초기: 목록에 있는 2015–현재의 모든 `(연도, 보고서, 4제표)`를 받는다.  
이후 **분기마다**:

1. `list.do`로 생성일자를 읽는다.
2. 새로 올라온 당해 연도 1Q/반기/3Q/사업보고서 4 ZIP을 받는다.
3. 이미 적재한 과거 슬라이스라도 생성일자가 바뀌었으면 다시 받아 교체한다.
4. TXT를 풀어 4테이블에 넣는다.

제출 기한(분기·반기 45일, 사업보고서 약 90일) 이후에 생성일자가 찍힌 파일을 대상으로 한다. Hydra 당일 공시 Cron과 섞지 않는다. Puppy `load-source`(Argo)에는 아직 붙이지 않았다 — 1차는 로컬 `--apply-kubectl`.

dump: `data/opendart/raw/fnltt/{bsns_year}/{FQ|HY|TQ|FY}/{BS|PL|CF|CE}/{fl_nm}` (gitignore). 같은 파일명 dump가 있으면 다시 받지 않는다. git fixture는 합성 TXT 소수 행만.

```bash
.venv/bin/python -m pipeline.opendart.fnltt --years 2015-2026 --apply-kubectl
.venv/bin/python -m pipeline.opendart.fnltt --views-only --apply-kubectl   # line_id 채움 + 집계 view 재생성 + 상세 view
```

## 결정

| 항목 | 내용 |
|------|------|
| 테넌트 / 스토어 | `dart` / `puppy`. schema `dart`. Hydra ingest/`loom`에 넣지 않음 |
| 범위 | 목록의 전체 기업. `sources.yaml` 샘플 `corp_codes`로 자르지 않음 |
| 키 | `stock_code`·`corp_code` 문자열. 앞자리 0 유지 |
| 연결/별도 | 둘 다 적재. `fs_div`로 구분. 연결만 남기지 않음 |
| catalog | 재무 테이블은 Puppy 그래프 mapping 전. SQL 원천으로만 둠 |
| 키 파일 | 일괄다운로드는 사이트 ZIP. `DART_CRTFC_KEY`는 `corp_master` 조인에만 필요 |

## 순서

1. `dart.corp_master` 적재 ([corp-master.md](corp-master.md))
2. `list.do` → 대상 ZIP 목록
3. ZIP 수신·압축 해제 → TXT 파싱
4. `CREATE TABLE` `fs_bs` · `fs_is` · `fs_cf` · `fs_sce` 후 슬라이스 교체 적재
5. `stock_code`로 `corp_code` 채움
6. 분기 작업에서 생성일자 변경분만 반복

## 검증

- 목록의 연도·보고서·4제표 ZIP이 dump에 있고, 멤버 TXT가 cp949 탭으로 읽힘
- 2026 1분기 BS 기준: 상장 `stock_code` 6자리, `[null]`은 빈 `stock_code`, 행이 네 테이블에 들어감
- `fs_is`에 손익계산서와 포괄손익계산서가 모두 있음
- `fs_sce` 일반 파일이 구성요소 긴 형식으로 풀림
- 같은 슬라이스를 생성일자 그대로 재실행해도 행 수가 늘지 않음
- fixture는 합성. live dump는 gitignore
- 성공: 한 분기 4제표 전체 기업 행이 schema `dart`에서 조회된다

## 열어 둔 점

- 새 분기마다 빈 이름이 생기면 alias 표를 수동으로 갱신해야 한다. 자동화(제출사 `list.json` 매칭)는 건수가 늘면 검토.
- Puppy Argo에 분기 Cron으로 붙일지(`--dsn` COPY 경로 필요). 1차는 로컬 수동 실행.
- `deploy/k8s/base/puppy-postgres.yaml`은 `puppy-postgres-data` PVC(40Gi)를 마운트해 Pod 재생성 후에도 적재분을 유지한다(구 `emptyDir` 기동 중인 파드를 교체할 때는 교체 전 `pg_dump`로 백업).
