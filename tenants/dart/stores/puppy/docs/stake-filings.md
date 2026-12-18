# 지분공시 (`majorstock` · `elestock`) → `dart.major_stock` · `dart.exec_stock`

Open DART 지분공시 종합정보 2종을 schema `dart` 테이블에 넣는다.  
테넌트 `dart` / 스토어 `puppy` 범위: [../PLAN.md](../PLAN.md). 테이블 배치: [../DESIGN.md](../DESIGN.md).  
기업 키는 [corp-master.md](corp-master.md)의 `dart.corp_master`. 적재 CLI는 `pipeline.opendart.stake`. 스케줄(Cron)은 아직 없다.

## 출처

| API | 테이블 | 내용 |
|-----|--------|------|
| [`majorstock.json`](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS004&apiId=2019021) 대량보유 상황보고 | `dart.major_stock` | 5% 이상 보유자의 보고 이력 |
| [`elestock.json`](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS004&apiId=2019022) 임원·주요주주 소유보고 | `dart.exec_stock` | 임원·10% 이상 주주의 소유 변동 이력 |

요청 인자는 `crtfc_key`와 `corp_code`뿐이다. **회사 1회 호출로 전체 이력**이 온다(삼성전자 `elestock` 3,405건). 일자·연도 인자가 없다.  
대상은 `dart.corp_master`에서 `stock_code`가 있는 상장사(2026-12-18 4,028개)다. 비상장은 이 두 보고 의무가 거의 없어 제외한다. 2종 × 4,028 ≈ 8천 호출.  
응답은 HTTP 200에 `status`가 있다. `000` 정상, `013` 없음, `020` 호출 한도(전체 합산 하루 20,000건). 한도는 `corp_profile`과 같은 키를 나눠 쓴다.

## 컬럼

공통 열 `rcept_no`(14자리 문자열) · `rcept_dt`(date) · `corp_code` · `corp_name` · `repror`(보고자명).  
금액·수량·비율은 쉼표를 지운 `numeric`. 빈 값·`-`는 null. 문자열은 trim 하지 않고 원문 그대로 둔다.

| 테이블 | 나머지 열 (API 필드명 그대로) |
|--------|-----------------------------|
| `dart.major_stock` | `report_tp`, `stkqy`, `stkqy_irds`, `stkrt`, `stkrt_irds`, `ctr_stkqy`, `ctr_stkrt`, `report_resn` |
| `dart.exec_stock` | `isu_exctv_rgist_at`, `isu_exctv_ofcps`, `isu_main_shrholdr`, `sp_stock_lmp_cnt`, `sp_stock_lmp_irds_cnt`, `sp_stock_lmp_rate`, `sp_stock_lmp_irds_rate` |

`report_resn`은 줄바꿈을 포함한다(CSV 따옴표로 보존). PK는 없다. 같은 접수에 보고자 행이 여럿일 수 있어, 완전히 같은 행만 한 번으로 줄인다. 인덱스 `(corp_code)`, `(rcept_no)`.  
`repror`는 사람 이름이거나 법인명이다. 사람 키가 없어(동명이인 구분 불가) `Person`으로 올리지 않는다. 그래프 매핑은 ontology 확장 후 별도 결정이다.

## 적재 · 이어받기

- 회사별로 한 트랜잭션: 그 회사의 기존 행 삭제 → `COPY` → 진행표 갱신. 재실행하면 그 회사 이력이 통째로 교체된다.
- 진행표 `dart.stake_fetch (corp_code, api, status, fetched_at)`. `013`(없음)도 `status`로 기록해 다시 부르지 않는다. 마스터에서 아직 진행표에 없는 `(corp_code, api)`만 대상이다.
- `--daily-limit`(기본 19000)에 닿거나 `020`을 받으면 거기서 멈추고 다음 날 같은 명령을 다시 실행한다. 한도 오류는 진행표에 쓰지 않는다.
- 응답 JSON은 `data/opendart/raw/stake/{api}/{corp_code}.json`(gitignore)에 저장한다. dump가 있으면 API를 부르지 않고 읽는다 — Pod 재생성 후 복구가 호출 없이 가능.
- 새 공시를 반영하려면 진행표를 비우고(`TRUNCATE dart.stake_fetch`) dump를 지운 뒤 다시 돌린다. 분기·월 스케줄은 구현 때 정한다.

```bash
.venv/bin/python -m pipeline.opendart.stake --apply-kubectl
```

## 검증

- 합성 응답으로: 숫자 정규화(쉼표·`-`), 중복 제거, `013` 빈 결과, `020` 중단, dump 재사용, 진행표 기록
- 실행 후 `dart.major_stock`·`dart.exec_stock`에 삼성전자(`00126380`)의 `majorstock` 40건·`elestock` 3,405건
- 같은 명령을 다시 실행해도 호출·행이 늘지 않음(진행표)

## 열어 둔 점

- 두 API는 문서 D001(`majorstock`)·D002(`elestock`)의 보고서 단위 요약이다(`rcept_no` 공유). 건별 거래(변동일·단가)·특별관계자 내역은 문서에만 있다. 지분 정본 규칙: [ROADMAP.md](../../../../../ROADMAP.md) 결정 로그 2026-12-18.

- 지분 보고자 ↔ 회사 관계를 그래프에 올릴지. 보고자 식별 키가 없어 ontology(`Person`·`Organization`) 확장과 함께 결정.
- 새 공시 반영 주기(분기 Cron이 `corp_code` 전체를 다시 도는 건 하루 한도의 40%).
