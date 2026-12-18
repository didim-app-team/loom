# 기업마스터 (`corpCode` → `dart.corp_master`)

Open DART 공시대상회사 전체 목록을 schema `dart`의 기업마스터 테이블에 넣는 계획.  
테넌트 `dart` / 스토어 `puppy` 범위: [../PLAN.md](../PLAN.md). 테이블 배치: [../DESIGN.md](../DESIGN.md).  
적재 CLI는 `pipeline.opendart.pg --corp-master`. 스케줄(Cron)은 아직 없다.

## 출처

전체 마스터는 [기업개황](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019002)으로 받지 않는다.  
`company.json`은 `corp_code`가 필수라 회사 1곳만 준다. 일괄 파일이 없다.

전체 목록 원천은 [고유번호 개발가이드](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019018)다.  
`GET https://opendart.fss.or.kr/api/corpCode.xml` · 요청은 `crtfc_key`만.  
응답은 ZIP 바이너리. 압축 안 `CORPCODE.xml`의 `list`가 공시대상회사 전체다.  
2026-12-17 수신분: `list` 120,332행, `stock_code` 있는 행 4,028.

| 원천 | 호출 | 범위 | 필드 |
|------|------|------|------|
| `corpCode.xml` | 1회 ZIP | 공시대상회사 전체 | `corp_code`, `corp_name`, `corp_eng_name`, `stock_code`, `modify_date` |
| `company.json` | `corp_code`마다 1회 | 회사 1곳 | 위 이름·종목 + 대표자, 주소, 사업자번호, 업종, 결산월 등 |

`modify_date`는 기업개황정보 최종변경일자다. 마스터 갱신 때 이 값을 본다.

## 컬럼

| XML | `dart.corp_master` | 규칙 |
|-----|--------------------|------|
| `corp_code` | `corp_code` PK | 8자리 **문자열**. 앞자리 0 유지 |
| `corp_name` | `corp_name` | 정식명칭 |
| `corp_eng_name` | `corp_eng_name` | 없으면 빈 문자열 |
| `stock_code` | `stock_code` | 상장만 6자리 문자열. 비상장은 빈 값. 숫자로 읽지 않음 |
| `modify_date` | `modify_date` | `YYYYMMDD` 문자열 |

개황 상세(`ceo_nm`, `adres`, `bizr_no`, `induty_code`, `acc_mt` 등)는 `corp_master`에 넣지 않는다. 별 테이블 `dart.corp_profile` — [corp-profile.md](corp-profile.md).

## 결정

- 테이블 이름은 `dart.corp_master` (기업마스터). 그래프 `Organization` 테이블 `dart.organizations`와 분리한다.
- 전체 목록은 `corpCode.xml` 한 파일로 받는다. 마스터를 채우려고 `company.json`을 전 회사에 돌리지 않는다.
- 전체 목록을 그대로 둔다. 비상장(`stock_code` 공백)을 오류로 보지 않는다.
- `organizations`는 파일럿 샘플(`sources.yaml` `corp_codes`)만 유지한다. 마스터 전체를 Puppy `Organization`으로 올리지 않는다.
- 이후 `company` · `exctvSttus` · `list` 호출의 `corp_code`는 마스터에서 고른다.
- 전 회사 `company.json`은 `dart.corp_profile` 적재가 호출한다. `fetch_source` · 샘플 `opendart.pg`는 샘플 `corp_codes`만 본다.
- 전 회사 개황은 `dart.corp_profile`에 둔다. 개인 키 하루 한도(`020`) 때문에 여러 날 받는다. [corp-profile.md](corp-profile.md).
- ZIP·XML dump는 `data/opendart/raw/corp_code/` (gitignore). git fixture는 합성 소수 행만.
- 실패도 HTTP 200일 수 있다. ZIP이 아니면 본문 `status`를 본다. `000`만 적재, `013` 빈 결과, `020` 실패.
- 적재는 `corp_code` 기준 upsert. 키는 `env:DART_CRTFC_KEY`만.
- 갱신은 ZIP을 다시 받아 전체 upsert. `modify_date`가 바뀐 행만 개황을 다시 칠 필요는 1차에 없다.

## 순서

1. `corpCode.xml` ZIP 수신 → `CORPCODE.xml` 파싱
2. `CREATE TABLE dart.corp_master` 후 upsert
3. 샘플 `corp_code`가 마스터에 있는지 확인
4. 기존 `organizations` / `persons` / `works_at` 적재는 샘플 범위 유지. 필요하면 그 샘플만 `company.json`

## 검증

- 행 수 = XML `list` 수, `corp_code` 중복 없음
- `00126380`처럼 앞자리 0이 있는 코드가 문자열로 남음
- 상장 행 `stock_code` 길이 6, 비상장은 빈 값
- 마스터 적재 경로가 `company.json`을 호출하지 않음
- Puppy catalog는 아직 `dart.organizations`를 본다. `corp_master`는 조회·선별용 원천

## 실행

```bash
set -a && source .env && set +a
.venv/bin/python -m pipeline.opendart.pg --tenant-id dart --sources tenants/dart/stores/puppy/sources.yaml --corp-master --apply-kubectl
```

ZIP·XML은 `data/opendart/raw/corp_code/`에 둔다. `--from-corp-zip`이면 네트워크 없이 다시 적재한다.  
Argo Cron에는 아직 넣지 않는다.

## 열어 둔 점

- 마스터는 5필드만 유지한다. 개황은 [corp-profile.md](corp-profile.md).
- 마스터 재수신 주기. 1차는 수동. 스케줄은 이후.
