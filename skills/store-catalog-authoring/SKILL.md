---
name: store-catalog-authoring
description: >-
  Places an adopted tenant ontology onto stores: decides which store hosts each
  entity/relationship, shapes relational sources into one view per type in the
  pipeline, writes tenants/<id>/stores/<store_id>/catalog.yaml (hosts, sources,
  mappings, ontology_version pin), and verifies it in three layers — compiler
  definition, source data (ids, duplicates, orphans, column types), and a live
  backend upload with competency-question queries. Use after ontology-authoring
  adopts a new ontology_version, when a store must host new types, or when
  catalog mappings, PuppyGraph schema uploads, or hosts coverage fail.
---

# store-catalog-authoring

채택된 `tenants/<id>/ontology.yaml`을 스토어에 **배치**한다. 산출물은 `tenants/<id>/stores/<store_id>/catalog.yaml`과, 원천을 타입 모양으로 맞추는 파이프라인 view다. 카탈로그 필드·교차 조인·중복 hosts 규칙의 정본은 [tenants/DESIGN.md](../../tenants/DESIGN.md)와 [compiler/DESIGN.md](../../compiler/DESIGN.md)이고 여기에 복사하지 않는다. 쓰지 않는 것: 논리 타입·속성 정의(→ `ontology-authoring`).

## 원칙

- **카탈로그는 이름만 바꾼다.** `mappings`는 온톨로지 속성명 → 원천 열 이름 대응뿐이다. 형 변환·합집합·중복 제거·합성 키·최신값 선택은 파이프라인이 만드는 view에서 한다(TDD, `pipeline/`). 한 타입 = 한 테이블 또는 view.
- **배치 근거는 원천이다.** 정형(DB) 원천은 puppy(view 매핑), 문서 추출은 hydra(ingest)에 둔다. 두 원천이 같은 타입을 채우면 둘 다 hosts에 넣는다(조회 시 `id_keys` 병합). 이때 `id_keys` 값 규칙이 두 스토어에서 같아야 한다 — 다르면 병합이 빈 매칭으로 조용히 실패한다.
- **검증은 3층이다.** 정의(컴파일) → 데이터(원천 SQL) → 실행(백엔드 업로드·CQ 질의). 유일성·고아 참조는 정의만 봐서는 안 잡힌다([Dimou et al., ISWC 2015](http://www.dit.unitn.it/~pavel/OM/articles/Dimou_iswc15.pdf)).
- **원천에는 읽기 전용으로 붙는다.** view 생성·적용은 파이프라인 CLI(`--apply-kubectl`)로만 한다. 검증용 임시 객체는 트랜잭션 안에서 만들고 `ROLLBACK` 한다.

## 절차

```
- [ ] 1. 입력 모으기
- [ ] 2. 배치 결정 (타입 × 스토어)
- [ ] 3. 원천 모양 맞추기 (파이프라인 view, TDD)
- [ ] 4. catalog.yaml 작성
- [ ] 5. 검증: 정의 → 데이터 → 실행
- [ ] 6. 채택 영향 정리·문서
```

**1. 입력 모으기.** 채택된 `ontology.yaml`(버전), `source-db-analysis` 9단계 **적재 명세**(정형) 또는 `unstructured-ontology-extraction` 추출 명세(문서), 현재 스토어 catalog 전부, CQ 경로(`data/<source>/gold/cq-paths.json`). 적재 명세가 없으면 그 skill부터 한다.

**2. 배치 결정.** 타입마다 한 줄씩 표로 적는다: `타입 | 원천(테이블.열 / 문서 유형) | 스토어 | 중복 hosts 여부 | 근거`. 컴파일러가 거부하는 조건을 먼저 맞춘다.

| 조건 | 위반 시 |
|---|---|
| 모든 온톨로지 타입이 ≥1 스토어 hosts에 있음 | `hosts coverage incomplete` |
| hosts 관계의 from·to 엔티티도 같은 스토어 hosts에 있음 | endpoint 오류 |
| puppy hosts 타입은 전부 `mappings`가 있고 `id_keys`를 매핑 | `missing from puppy catalog.mappings` |
| catalog `ontology_version` = SSOT | 컴파일·MCP 기동 거부 |

**3. 원천 모양 맞추기 (puppy).** 원천 테이블이 타입과 1:1이 아니면 파이프라인에 view를 만든다(테스트 먼저). 구현 예: `pipeline/src/pipeline/opendart/fnltt.py`(집계 materialized view·상세 view), `graph_views.py`(일반 view).

| 규칙 | 이유 |
|---|---|
| 노드 id 열은 null 없음·유일 | id 중복 노드는 조회가 틀린다 |
| 엣지는 `(from 키, to 키)`당 1행. 이력이 여러 행이면 최신 1행(`DISTINCT ON … ORDER BY 시각 DESC`), 행마다 값이 비는 열은 "값 있는 최신"(`first_value(col) OVER (… ORDER BY col IS NULL, 시각 DESC)`) | 컴파일러가 엣지 id = from+to 키로 만든다. 이력이 CQ에 있으면 이벤트 노드로(온톨로지 결정) |
| `float` → `float8`, `bool` → `boolean`, `string` → `text`(날짜도 `text`) | 정밀도 없는 `numeric`은 String, `date`는 Date로 읽혀 업로드가 실패한다 |
| 복합 `id_keys`는 엣지 from/to 열도 같은 개수·순서 | PuppyGraph가 끝점 id와 개수·순서·타입 일치를 요구 |
| 이름으로 개체를 판별(법인/개인 등)하면 모호한 행은 `pending`으로 빼고 건수를 적는다 | 오분류보다 누락이 추적 가능 |

**4. catalog.yaml 작성.** `hosts`, `sources`(`secret_ref`만, 비밀값 금지), `mappings.entities.<T>.fields`(속성 → 열), `mappings.relationships.<R>.from_fields`/`to_fields`(끝점 `id_keys` → 열)·`fields`, `ontology_version`. 반복 블록은 YAML anchor(`&`/`*`)를 쓴다. 매핑하지 않은 속성은 백엔드에 노출되지 않으니 3단계에서 열을 못 만든 속성은 보고서에 "미매핑"으로 남긴다. hydra는 `mappings: {}` · `sources: []`이고 hosts만 쓴다(적재는 ingest).

**5. 검증.** 순서대로, 앞 층이 통과해야 다음으로 간다.

*① 정의*
```bash
.venv/bin/pytest -q compiler pipeline mcp tenants
.venv/bin/python tenants/check_ontology_alignment.py
```
골든 drift는 의도한 변경인지 확인 후 재생성(compiler/DESIGN.md Commands).

*② 데이터* — 컴파일된 puppy 스키마 기준으로 원천을 읽기 전용 검사한다(SQL 앞에 `SET default_transaction_read_only = on`을 붙인다):
```bash
.venv/bin/python skills/store-catalog-authoring/scripts/catalog_check.py tenants/<id> --store puppy \
  --psql "kubectl -n <ns> exec -i deploy/<pg> -- env PGOPTIONS='-c statement_timeout=120000' psql -U <user> -d <db> -X" \
  [--only Organization,OFFICER_OF]
```
검사: 매핑 열 존재·타입(PuppyGraph 타입과 호환, materialized view 포함), 노드 id 중복·null, 엣지 id 중복, from/to 노드 없는 행. 문제가 있으면 종료 코드 1. 수백만 행 view는 `--only`로 나눠 돌리고 타임아웃을 늘린다. 출력의 `rows`를 적재 명세의 기대 건수와 대조한다. 어긋나면 view를 고치고(테스트 먼저) 다시. 검증용 임시 view가 필요하면 `BEGIN … ROLLBACK`.

*③ 실행* — 개발 백엔드에서만. 컴파일된 `puppy_schema`의 `catalog` 이름을 배포 catalog로 바꿔 업로드하고, 응답 `progress`에 Validation 경고가 없는지 본다. CQ 경로마다 Cypher 1개를 돌려 결과·지연을 적는다. **끝나면 원래 스키마를 다시 업로드해 복구한다**(배포 원본: `deploy/k8s/base/puppygraph.yaml`). 포트 포워딩은 백그라운드로 열고 끝나면 닫는다.

**6. 채택 영향·문서.** catalog를 바꾸면 같이 바뀌는 것: compiler 골든, hosts·allowed 타입을 하드코딩한 테스트, 스토어 `DESIGN.md` 테이블 표·`docs/`, 배치 결정(어느 스토어가 무엇을 호스팅) → `ROADMAP.md` 결정 로그. 커밋은 사용자가 요청할 때.

## 산출물

- `tenants/<id>/stores/<store_id>/catalog.yaml`, 필요한 파이프라인 view 코드·테스트·`docs/<주제>.md`.
- 보고서 「스토어 배치」 절(`data/<source>/reports/`, 로컬): 배치 표, 미매핑 속성, 데이터 검증 건수(기대 대비), 실행 검증 CQ 결과·지연, 열린 질문.
