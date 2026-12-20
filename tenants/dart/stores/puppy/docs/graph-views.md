# 그래프 view — 기업·임원·지분·공시 (G1 · G4~G6 · 지분변동)

`dart.corp_profile` · `dart.exec_stock` · `dart.major_stock` 위에 일반 view를 만들어 puppy `catalog.yaml`이 매핑한다. 원천 적재는 [corp-profile.md](corp-profile.md) · [stake-filings.md](stake-filings.md). 적재 CLI는 `pipeline.opendart.graph_views`. 근거는 로컬 보고서 `data/opendart/reports/opendart-db.md` §5.

원천 테이블이 바뀌면 일반 view라 바로 반영된다. 갱신 잡이 필요 없다.

## 공통 규칙

- 이름 비교 키 = 공백을 모두 지운 문자열. 저장값(`name`)은 원문 trim.
- `Person.ext_id` = `{corp_code}:{공백 제거 이름}:` (`keys.person_ext_id`, PG엔 생년월이 없어 빈값).
- 보고자 구분: 공백을 지운 보고자명이 `corp_master.corp_name`(공백 제거)과 같으면 법인. 후보가 여럿이면 상장사(`stock_code`)를 우선하고, 그래도 여럿이면 `pending`으로 두고 그래프에 올리지 않는다. 후보가 없으면 개인. `major_stock`·`exec_stock` 둘 다 같은 규칙이다(`exec_stock`에도 10% 이상 주주 법인 7곳이 있다).
- 지분 엣지는 `(보고자, 회사)`당 하나라 가장 최근 보고(`rcept_dt`, 같으면 `rcept_no`)를 쓴다. 보고 1건의 이력은 지분변동 이벤트로 남는다.

## view

| view | 그래프 | 원천·규칙 |
|------|--------|-----------|
| `dart.organization_v` | `Organization` | G1. `corp_master` 전체(기준 행) + `corp_profile` LEFT JOIN. `org_kind`←`corp_cls`(Y 유가증권·K 코스닥·N 코넥스·E 기타), `jurir_no` 13자리(자리표시 `0000000000000` 제외)·`bizr_no` 10자리·`acc_mt` 01~12 형식만, `established` `yyyy-mm-dd`, 빈 문자열은 null. 개황이 없는 회사는 `stock_code`·`name`만 채워진다 |
| `dart.stake_report_v` | (중간) | 두 보고 테이블 합집합. `form` D001(`major_stock`)·D002(`exec_stock`), `ratio`·`ratio_change`·`amount`(증감 주식수)·`reason`·`contract_ratio`·`holder_role`, `holder_kind` (`org`/`person`/`pending`), `holder_corp_code`, `holder_person_ext_id` |
| `dart.ceo_v` | (중간) | G4. `ceo_nm`을 `,`로 나누고 괄호 꼬리(`(각자대표)` 등) 제거·trim, 빈 항목 제외 |
| `dart.person_v` | `Person` | `ceo_v` + 개인 보고자. `ext_id` 중복은 하나로 |
| `dart.officer_of_v` | `OFFICER_OF` | 대표이사(`ceo_v`, `position=대표이사`, `source=corp_profile`) + `exec_stock` 개인 보고자 중 직위가 `-`가 아닌 행(`position`, `registered` 등기임원=true·비등기임원=false, `source=D002`, 최신 보고). 같은 쌍은 대표이사 우선 |
| `dart.filing_v` | `Filing` · `FILED_BY` | G5. 보고 1건 = `rcept_no`, `form`, `filed_at`=`rcept_dt`, `FILED_BY` → `corp_code` |
| `dart.holds_stake_v` | `HOLDS_STAKE` | G6. 법인 보고자 → 회사. `ratio`, `as_of`, `reason`, `contract_ratio`, `holder_role`, `canonical_source`=`form` |
| `dart.person_holds_stake_v` | `PERSON_HOLDS_STAKE` | 개인 보고자 → 회사. `exec_stock`은 `isu_main_shrholdr`가 `-`가 아닌 행만 |
| `dart.stake_event_v` | `CorporateEvent` · `DISCLOSES` | 보고 1건 = `CorporateEvent{kind=지분변동, ext_id="지분변동\|rcept_no", event_date, amount}`. `DISCLOSES`는 `rcept_no`(Filing) → 이벤트 |
| `dart.org_participates_v` · `person_participates_v` | `ORG_PARTICIPATES_IN` · `PERSON_PARTICIPATES_IN` | 보고자 → 이벤트, `role=보고자`, `ratio`(보고 후), `ratio_change` |

숫자는 PuppyGraph가 DOUBLE로 읽도록 `float8`, 날짜는 문자열 속성이라 `text`로 내보낸다.

```bash
.venv/bin/python -m pipeline.opendart.graph_views --apply-kubectl
```

## 검증

- SQL 생성 단위 테스트: view 이름·키 규칙·우선순위
- 적용 후 라이브 건수: 보고 318(=Filing·지분변동 이벤트), 대표이사 쌍 ≈32.7k, `ext_id` 중복 0
- puppy 카탈로그 컴파일 → PuppyGraph 업로드 → CQ-36·37·38 질의

## 열어 둔 점

- 개황(`corp_profile`) 수집 순서는 상장사 → 재무 보유사 → 나머지다(`pipeline.opendart.pg --corp-profile`). 전체 수집 전에는 분류 속성이 비는 회사가 있다.
- 대표이사 칸에 법인명(펀드 운용사 등)이 들어간 행도 `Person`이 된다.
- `FILED_BY`의 대상은 보고자가 아니라 대상 회사(`corp_code`)다(DART 공시 목록 기준).
- hydra 문서 추출의 `Person`은 생년월이 있어 이 view의 `Person`과 `ext_id`가 다르다. 병합은 ER 단계.
