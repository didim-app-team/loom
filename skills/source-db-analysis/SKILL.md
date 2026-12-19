---
name: source-db-analysis
description: >-
  Profiles a relational source (PostgreSQL etc.) read-only — inventory, column
  profiles, keys, inferred joins, table roles — and writes ontology candidates
  with evidence. Domain-agnostic. Use before ontology authoring when a tenant's
  source is a database or loaded tables, or when the user asks to analyze DB
  data, schemas, or tables for entities and relationships.
---

# Source DB analysis

관계형 원천을 **읽기 전용**으로 분석해 온톨로지 후보를 만든다. `ontology.yaml`·catalog는 쓰지 않는다(그건 `ontology-authoring` · `store-catalog-authoring`).

## 원칙

- **사용 목적이 우선순위를 정한다.** 시작 전에 "이 데이터로 무엇을 답하려는가"를 3~5줄로 받는다. 없으면 사용자에게 묻는다. 묻지 않고 추정으로 진행했다면 보고서 머리와 사용자 응답에 "추정·확인 필요"로 표시한다.
- **현재 온톨로지에 맞춰 보지 않는다.** 데이터에 있는 것을 먼저 전부 목록화하고, 기존 온톨로지와의 비교(gap)는 마지막 단계에서만 한다.
- 쓰기·DDL 금지. 큰 테이블은 `TABLESAMPLE`/`LIMIT`로 프로파일하고 그 사실을 기록한다.
- 모든 결론에 증거(쿼리·수치)를 남긴다. 추정은 추정이라고 표시한다.

## 절차

```
- [ ] 0. 사용 목적 3~5줄
- [ ] 1. 범위: 접속(읽기 계정)·schema 목록·제외 대상
- [ ] 2. 인벤토리: 테이블·행 수·크기·코멘트
- [ ] 3. 컬럼 프로파일: 타입·null률·distinct·샘플·패턴
- [ ] 4. 키: 선언 PK/UK/FK + 추정 키·조인
- [ ] 5. 테이블 역할 분류 + 우선순위표
- [ ] 6. 후보 도출 (엔티티·관계·속성·표로 남길 것)
- [ ] 7. 식별 연결: 교차 키 커버리지
- [ ] 8. 기존 온톨로지와 gap → 보고서
- [ ] 9. 적재 명세 (gap의 "적재 규칙" 항목)
```

**0. 사용 목적** — 시작 전에 "이 데이터로 무엇을 답하려는가"를 사용자에게 묻거나 3~5줄로 정리한다. 이후 5단계 관련도 판정의 기준이 된다.

**1. 범위** — 읽기 전용 계정을 확인하고 대상 스키마·제외 대상(시스템 카탈로그, 마이그레이션 이력 테이블, 임시/백업 테이블)을 정한다. 대용량 테이블 프로파일 시 읽기 보호(`statement_timeout` 등)를 건다.

접속 예시(세션 단위 읽기 전용 강제). 클러스터 안 Pod이면 `kubectl exec`에 **`-i`를 반드시** 붙인다(없으면 heredoc 쿼리가 빈 출력을 낸다).

```sh
kubectl -n <ns> exec -i deploy/<pg> -- env \
  PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=30000' \
  psql -U <user> -d <db> <<'SQL'
SELECT 1;
SQL
```

**2. 인벤토리 (PostgreSQL 기준; 타 RDB는 `information_schema.tables` 사용)**

```sql
SELECT n.nspname, c.relname, c.reltuples::bigint AS est_rows,
       pg_size_pretty(pg_total_relation_size(c.oid)) AS size,
       obj_description(c.oid) AS comment
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r','p','v','m') AND n.nspname = :schema
ORDER BY pg_total_relation_size(c.oid) DESC;
```

**3. 컬럼 프로파일** — PostgreSQL이면 `pg_stats`(`null_frac`, `n_distinct`, `most_common_vals`)를 먼저 보고, 타 RDB이거나 통계가 부족하면 `LIMIT`/`TABLESAMPLE` 표본 쿼리로 확인한다. 패턴 표시: 코드형(고정 길이·선행 0), 식별자형, 날짜/기간, 금액/비율, 자유 텍스트, enum. 추가로 확인한다:
- **상수 컬럼**(distinct 1): 정보 없음 → 후보에서 제외.
- **식별자 형식 적합률**: 정규식으로 자리수·형식에 맞는 비율(예: 13자리 법인등록번호), 채움률 대비 distinct.
- **이름 컬럼 중복률**: `count(DISTINCT name)` vs `count(*)` — 중복이 있으면 이름은 키가 될 수 없다고 기록.
- **이름 공백·표기 변형**: 사람·법인명에 공백·괄호 변형이 있으면 정규화 필요로 기록.
- **혼합 유형 컬럼**: 한 컬럼에 사람·법인 등 여러 유형이 섞여 있고 구분 컬럼이 없으면, 분류 방법(예: 마스터 상호 매칭)과 그 커버리지를 잰다.

**4. 키**
- 선언: `information_schema.table_constraints` / `key_column_usage`.
- 추정 유일키: `count(*) = count(DISTINCT cols)` (표본이 아니라 전체로 확정). 단, 수백만 행 이상 대형 테이블이나 팩트·로그 후보는 5단계 역할 분류 후 **마스터·브리지 후보에 한해서만** 실행해 DB 부하를 피한다.
- 추정 조인: 이름·타입이 같은 컬럼 쌍 → 포함률 `|A ∩ B| / |A|` 측정. 95% 미만은 원인(누락·이력·형식 차이)을 적는다.
- 행마다 유일한 문서·접수 번호(예: `rcept_no`)가 있으면 문서(Filing)·출처 엔티티를 파생할 수 있다고 기록한다.
- 같은 사실을 담은 두 원천(예: 프로필의 대표자 ↔ 임원 테이블의 대표이사)은 **일치율**을 재서 어느 쪽을 정본으로 쓸지 근거를 남긴다.

**5. 테이블 역할**

| 역할 | 신호 | 후보 |
|------|------|------|
| 마스터 | 안정 키 1개, 속성 위주, 행 수 ≈ 개체 수 | 엔티티 |
| 브리지 | 외래 키 2개 이상 + 소수 속성 | 관계 |
| 사건/거래 | 시각 + 참여 키 + 값 | 관계(속성 포함) 또는 이벤트 엔티티 |
| 팩트/측정 | 기간 × 항목 × 수치, 행 수 매우 큼 | **그래프에 올리지 않고 표로 유지**(SQL 조회) |
| 코드/룩업 | 작은 code→name | 속성 값 도메인 |
| 적재 상태·로그 | fetch 상태, 배치 이력 | 제외 |

역할을 정한 뒤 테이블마다 `행 수 · 역할 · 목적 관련도(상/중/하 + 어떤 목적 문장 때문인지) · 순위`를 매긴다.

**6. 후보 도출** — 관련도 `상` 테이블부터 5단계 역할 매핑에 따라 [온톨로지 후보](../README.md#2-온톨로지-후보)(엔티티·관계·이벤트·그래프 밖에 둘 것)를 도출한다.

**7. 식별 연결** — 엔티티 후보마다 "다른 테이블·원천에서 이 키로 찾을 수 있는 비율"을 잰다. 이름만으로 연결되는 경우는 별도 표시(ER 대상).

**8. 기존 온톨로지와 gap** — 6단계 후보를 현재 온톨로지(`tenants/<id>/ontology.yaml` 등)와 비교해 추가/보류/제외 제안을 적는다. 비교 대상은 `ontology.yaml`만이 아니다:
- 파이프라인의 키·`ext_id` 생성 코드와 온톨로지 주석이 일치하는가.
- 질문 경로 파일(`cq-paths.json` 등)이 요구하는 속성이 후보에 모두 있는가.

각 제안을 **스키마 변경 / 적재 규칙(파이프라인) / 보류** 중 하나로 분류한다. 스키마 변경만 `ontology-authoring`의 입력이 된다.

**9. 적재 명세** — 구조화 원천은 추출(LLM·게이트·골드셋)이 아니라 결정적 매핑이므로 별도 추출 스킬 없이 여기서 명세한다. 대상 타입·속성마다 한 행: `소스(table.col) → 대상(Type.prop 또는 REL.prop) · 변환·정규화 · null/자리표시값 처리 · 검증 쿼리(기대 건수)`. 아직 온톨로지에 없는 속성은 gap 번호를 붙여 표시한다. 이 표가 파이프라인 구현(TDD)과 `store-catalog-authoring` mappings의 입력이다.

## 보고서

`data/<source>/reports/<source>-db.md`. 형식: [원천 프로파일](../README.md#1-원천-프로파일)(단위 = 테이블; `구조`는 PK/FK·컬럼 수, `추출 경로`는 테이블 역할·SQL/그래프) + [온톨로지 후보](../README.md#2-온톨로지-후보). 추가로 DB 전용 섹션:

- 인벤토리 표 (table · 행 수 · 역할 · 비고)
- 키·조인 표 (from.col → to.col · 포함률 · 선언/추정)
- 표로 유지할 팩트 목록과 그 이유
- 적재 명세 표 (9단계)
