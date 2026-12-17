# 기업마스터 (`corpCode` → `dart.corp_master`)

Open DART 공시대상회사 전체 목록을 schema `dart`의 기업마스터 테이블에 넣는 계획.  
테넌트 범위: [../PLAN.md](../PLAN.md). 테이블 배치: [../DESIGN.md](../DESIGN.md).  
아직 구현하지 않는다.

## 출처

[고유번호 개발가이드](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019018)  
`GET https://opendart.fss.or.kr/api/corpCode.xml` · 요청은 `crtfc_key`만.  
응답은 ZIP 바이너리. 압축 안 `CORPCODE.xml`의 `list`가 공시대상회사 전체다.

## 컬럼

| XML | `dart.corp_master` | 규칙 |
|-----|--------------------|------|
| `corp_code` | `corp_code` PK | 8자리 **문자열**. 앞자리 0 유지 |
| `corp_name` | `corp_name` | 정식명칭 |
| `corp_eng_name` | `corp_eng_name` | 없으면 빈 문자열 |
| `stock_code` | `stock_code` | 상장만 6자리 문자열. 비상장은 빈 값. 숫자로 읽지 않음 |
| `modify_date` | `modify_date` | `YYYYMMDD` 문자열 |

## 결정

- 테이블 이름은 `dart.corp_master` (기업마스터). 그래프 `Organization` 테이블 `dart.organizations`와 분리한다.
- 전체 목록을 그대로 둔다. 비상장(`stock_code` 공백)을 오류로 보지 않는다.
- `organizations`는 파일럿 샘플(`sources.yaml` `corp_codes`)만 유지한다. 마스터 전체를 Puppy `Organization`으로 올리지 않는다.
- 이후 `company` · `exctvSttus` · `list` 호출의 `corp_code`는 마스터에서 고른다.
- ZIP·XML dump는 `data/opendart/raw/corp_code/` (gitignore). git fixture는 합성 소수 행만.
- 실패도 HTTP 200일 수 있다. ZIP이 아니면 본문 `status`를 본다. `000`만 적재, `013` 빈 결과, `020` 실패.
- 적재는 `corp_code` 기준 upsert. 키는 `env:DART_CRTFC_KEY`만.

## 순서

1. `corpCode.xml` ZIP 수신 → `CORPCODE.xml` 파싱
2. `CREATE TABLE dart.corp_master` 후 upsert
3. 샘플 `corp_code`가 마스터에 있는지 확인
4. 기존 `organizations` / `persons` / `works_at` 적재는 샘플 범위 유지

## 검증

- 행 수 = XML `list` 수, `corp_code` 중복 없음
- `00126380`처럼 앞자리 0이 있는 코드가 문자열로 남음
- 상장 행 `stock_code` 길이 6, 비상장은 빈 값
- Puppy catalog는 아직 `dart.organizations`를 본다. `corp_master`는 조회·선별용 원천
