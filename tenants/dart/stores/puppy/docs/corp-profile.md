# 기업개황 (`company.json` → `dart.corp_profile`)

Open DART 기업개황을 schema `dart`의 개황 테이블에 넣는 계획.  
테넌트 `dart` / 스토어 `puppy` 범위: [../PLAN.md](../PLAN.md). 테이블 배치: [../DESIGN.md](../DESIGN.md).  
기업 키는 [corp-master.md](corp-master.md)의 `dart.corp_master`를 먼저 둔다.  
적재 CLI는 `pipeline.opendart.pg --corp-profile` (Argo 스케줄: `loom-puppy-stage1-daily`).

## 출처

[기업개황 개발가이드](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019002).  
`GET https://opendart.fss.or.kr/api/company.json` · 요청은 `crtfc_key`와 `corp_code`.  
회사 1곳 JSON. 일괄 파일이 없다.

대상은 `dart.corp_master`의 전체 `corp_code`다. 상장만 고르지 않는다.  
2026-12-17 마스터 120,332행. 개인 인증키 한도는 오픈API 전체 합산 하루 20,000건이라 여러 날에 나눈다.

## 컬럼

| JSON | `dart.corp_profile` | 규칙 |
|------|---------------------|------|
| `corp_code` | `corp_code` PK | 8자리 **문자열**. 앞자리 0 유지. `corp_master` FK |
| `corp_name` | `corp_name` | 정식명칭 |
| `corp_name_eng` | `corp_name_eng` | 없으면 빈 문자열 |
| `stock_name` | `stock_name` | 종목명 또는 약식명칭 |
| `stock_code` | `stock_code` | 상장 6자리 문자열. 없으면 빈 값 |
| `ceo_nm` | `ceo_nm` | 대표자명 |
| `corp_cls` | `corp_cls` | Y/K/N/E |
| `jurir_no` | `jurir_no` | 법인등록번호. 문자열 |
| `bizr_no` | `bizr_no` | 사업자등록번호. 문자열 |
| `adres` | `adres` | 주소 |
| `hm_url` | `hm_url` | 홈페이지 |
| `ir_url` | `ir_url` | IR 홈페이지 |
| `phn_no` | `phn_no` | 전화 |
| `fax_no` | `fax_no` | 팩스 |
| `induty_code` | `induty_code` | 업종코드. 문자열 |
| `est_dt` | `est_dt` | `YYYYMMDD` 문자열 |
| `acc_mt` | `acc_mt` | 결산월 `MM` 문자열 |
| `status` | `status` | `000` 정상, `013` 조회 없음 |

없는 필드는 빈 문자열. 숫자로 읽지 않는다.

## 결정

- 테이블 이름은 `dart.corp_profile`. `corp_master` 5필드와 분리한다.
- 하루 호출 상한 기본 **19,000**. 다른 Open DART 호출과 합쳐 20,000을 넘기지 않게 여유를 둔다.
- 이미 `corp_profile`에 있는 `corp_code`는 건너뛴다. 다음 날은 남은 행만 이어 받는다.
- 순서: 대량보유 보고자 법인(`stake_report_v.holder_corp_code`, 뷰가 있을 때) → 상장사(`stock_code` 있음) → 재무 요약(`fs_is_summary`)이 있는 회사 → 나머지, 각 그룹 안은 `corp_code` 오름차순. `fs_is_summary`가 없으면 상장사 → 나머지.
- `status` `000`만 필드를 채운다. `013`은 빈 필드 + `status=013`으로 남겨 재호출하지 않는다.
- `020`(호출 한도)이면 그날은 멈추고, 받은 행은 유지한다. 다음 실행이 이어 간다.
- 그 외 `status`는 실패다. 호출 사이 0.1초를 둬 분당 1,000회에 닿지 않게 한다.
- JSON dump는 `data/opendart/raw/company/{corp_code}.json` (gitignore). 키는 파일에 넣지 않는다.
- catalog에는 직접 매핑하지 않는다. `Organization`은 `corp_master` + 이 테이블을 합친 view `dart.organization_v`로 나간다 — [graph-views.md](graph-views.md).

## 순서

1. `dart.corp_master`가 있다
2. `CREATE TABLE dart.corp_profile`
3. 마스터에 있고 개황에 없는 `corp_code`를 하루 상한만큼 `company.json`
4. upsert 후 dump
5. 남은 행이 있으면 다음 날 같은 명령을 다시 실행

약 12만 행이면 상한 19,000 기준 7일 전후다.

## 검증

- `corp_code`·`stock_code`·등록번호가 문자열, 앞자리 0 유지
- 적재 SQL에 `crtfc_key`가 없음
- 이미 있는 행은 API를 다시 부르지 않음
- `020` 이후에도 이미 쓴 행은 남음
- 하루 호출 수가 `--daily-limit`을 넘지 않음

## 실행

```bash
set -a && source .env && set +a
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart --corp-profile --apply-kubectl
```

남은 행이 있으면 다음 날 같은 명령을 다시 실행한다. `--daily-limit`으로 그날 상한을 바꿀 수 있다.  
`--workers N`(기본 4, Argo 스케줄은 1)이면 `company.json`을 N개 동시 요청으로 받는다. 하루 상한은 그대로이고 시간만 줄며, 결과는 `corp_code` 순서대로 dump·upsert하고 `020`을 받으면 진행 중이던 요청만 마치고 멈춘다(최대 N-1건 초과 호출). 연결 끊김은 getter가 백오프 재시도하고, 끝내 실패해도 이미 받은 행은 먼저 upsert한 뒤 멈춘다.  
Argo Cron에는 아직 넣지 않는다.

## 열어 둔 점

- `modify_date`가 바뀐 회사만 개황을 다시 받을지. 1차는 없는 행만 채운다.
