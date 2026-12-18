---
name: source-document-analysis
description: >-
  Profiles a document source before any ontology work: full type taxonomy with
  volumes, stratified samples with a manifest, measured format/encoding/size/
  structure/identifier coverage via a bundled profiler, per-type parse path and
  difficulty, and a priority table (volume x purpose relevance x difficulty).
  Domain-agnostic. Use when a new document source (filings, reports, contracts,
  web pages) arrives or when deciding which document types to extract first.
---

# Source document analysis (원천 프로파일링)

문서 원천이 **무엇이 얼마나, 어떤 형태로** 있는지 재고 **어떤 유형부터 구현·적재할지** 정한다. 엔티티·관계 후보와 온톨로지 gap은 만들지 않는다 — 그건 `unstructured-ontology-extraction`.

## 원칙

- **우선순위는 구현·적재 순서다. 스키마 범위가 아니다.** 온톨로지 발견은 전 유형을 대상으로 하므로 관련도가 낮아도 단위 표에서 빼지 않는다.
- **사용 목적이 우선순위를 정한다.** 시작 전에 "이 데이터로 무엇을 답하려는가"를 3~5줄로 받는다. 없으면 사용자에게 묻는다.
- **현재 온톨로지·키워드로 표본을 고르지 않는다.** 원천의 유형 체계를 끝까지 펼친 뒤 층화 추출한다.
- **선언을 믿지 말고 잰다.** charset·확장자·문서명은 실제 바이트로 확인한다. 측정은 번들 스크립트로 해서 실행마다 같은 값을 낸다.
- API 한도·이용약관을 지키고 호출 수를 기록한다. 원본은 gitignore된 `data/<source>/raw/`에 둔다.

## 절차

```
- [ ] 0. 사용 목적 3~5줄
- [ ] 1. 유형 체계 + 기간 내 건수 (0건 유형 걸러내기)
- [ ] 2. 층화 표본 + manifest
- [ ] 3. 프로파일 실행 (scripts/doc_profile.py)
- [ ] 4. 유형별 구조 + 문서 변형(정정·철회·요약판) 확인
- [ ] 5. 유형별 추출 경로·난이도 (잠정)
- [ ] 6. 우선순위표 (구현·적재 순서)
- [ ] 7. 식별·중복·정정 규칙 → 보고서
```

**1. 유형 체계** — 공식 코드표 전체를 출처와 함께 적고, 기간(예: 최근 3개월) 내 건수를 유형마다 조회한다. 0건 유형은 "미발생"으로 표시만 한다. 코드 아래 하위 유형은 **문서 안의 서식 코드**(문서명 태그의 코드 속성 등)를 먼저 찾아 키로 쓰고, 없을 때만 제목 정규화 규칙을 정한다.

**2. 층화 표본** — 유형마다 하위 유형이 다른 문서 1~2건, 건수가 큰 유형은 더 넓게(예: 8건). 당일분은 원본 생성이 늦을 수 있어 하루 이상 지난 문서를 우선한다.
- **원본과 변형(정정·철회)을 다른 층으로 뽑는다.** 유형마다 원본을 먼저 채우고 변형은 1건씩 따로. 목록 제목의 정정 표지(예: `[기재정정]`)로 거른다. 최근 문서만 고르면 정기 제출 문서는 제출기가 지난 뒤 정정본만 걸린다 — 정기 문서는 **제출기 구간**에서 원본을 고른다.
- manifest TSV: `group · doc_id · title · variant(원본/정정/철회) · status(ok/오류코드)`. 받지 못한 것도 남긴다. manifest는 문서와 다른 확장자(`.tsv`)로 둔다.

**3. 프로파일 실행** — 실행한다(읽을 필요 없음):

```bash
.venv/bin/python skills/source-document-analysis/scripts/doc_profile.py data/<source>/raw/<dir> \
  --manifest <manifest.tsv> --id-col <doc_id열> --group-col <유형열> \
  --id <키이름>='<정규식(그룹1)>' --code-attrs <의미코드 속성들> --min-codes 3 \
  --jsonl data/<source>/reports/document-profile.jsonl > /tmp/profile.md
```

- 출력: 유형별 건수 · 마크업 · 글자 수 범위 · 표 수 범위 · 의미 코드 보유 문서 수 · 인코딩 불일치 · 식별자 존재율 `n/N (고유 K)`.
- **서식 코드 `고유 K`가 문서 수 N에 가까우면 그 유형은 서식이 다른 문서군이다.** 단위 표의 단위를 서식 코드로 쪼개고(대표 서식별 1행) 후속 단계에 넘긴다. 상세유형 하나를 한 서식으로 취급하지 않는다.
- 변형 비율: 정정 표지가 문서 안에도 있으면(정정 장 ID 등) `--id corr='<표지 정규식(그룹1)>'`을 더해 유형별 정정본 수를 잰다. 한 유형이 전부 정정본이면 원본 구조는 **미관측**으로 적는다.
- `--id`·`--code-attrs`를 모르면 먼저 옵션 없이 돌리고 `document-profile.jsonl`의 `attrs`(속성명별 횟수·고유값 수)에서 고유값이 많은 속성을 찾아 다시 돌린다.
- 테스트: `.venv/bin/pytest skills`.

**4. 유형별 구조 + 문서 변형 확인** — 유형마다 대표 문서 1건을 열어 기록한다: 장(목차) ID 체계, 의미 코드 예시 3~5개(코드 · 라벨 · 값), 식별자 위치, 한 줄 요약("무엇에 관한 문서인가"). 후보 타입을 설계하지 않는다. 변형 문서(정정·철회·요약판·첨부)는 대표 1건씩 열어 **구조가 어떻게 달라지는지**(공통 머리의 위치, 표가 전·후로 중복되는지, 코드가 사라지는지)를 적는다 — 추출 단계의 파서가 이 차이를 처리해야 한다.

**5. 추출 경로·난이도**

| 경로 | 조건 |
|------|------|
| 결정적 | 의미 코드·고정 서식 표 |
| 표 파싱 | 코드 없는 고정 라벨-값 표 |
| LLM | 서술형·비정형 |
| 표 유지 | 대량 수치(그래프 아님) |
| 제외 | 서식·안내·중복 |

난이도: 하(결정적) · 중(표 파싱·짧은 LLM) · 상(장문 LLM·대형 문서·원본 미제공).

**경로는 잠정값이다.** 여기서는 문서 단위 측정(코드 유무)과 대표 문서로 정한다. 장 단위로 코드가 있는지는 `unstructured-ontology-extraction` 3단계가 확정하고, 다르면 그 단계가 이 보고서의 경로를 고친다.

**6. 우선순위표 (구현·적재 순서)** — 발생한 전 유형에 `건수 · 목적 관련도(상/중/하 + 어떤 목적 문장 때문인지) · 난이도 · 순위`. 순위 규칙: 관련도 상 → 난이도 낮은 순 → 건수 큰 순. 단위 표(전 유형)와 우선순위표를 함께 `unstructured-ontology-extraction`에 넘긴다 — 단위 표는 스키마 발견(1~6단계) 범위, 우선순위표는 구현(3·7~10단계) 순서.

**7. 식별·중복·정정** — 문서 ID, 문서 안 발행자 키와 형식별 존재율(3단계 수치), 같은 문서가 여러 유형에 잡히는지, 정정·철회가 원문을 무엇으로 가리키는지(접수번호/날짜만).

## 보고서

`data/<source>/reports/<source>-profile.md`. 형식: [../README.md#1-원천-프로파일](../README.md#1-원천-프로파일).
