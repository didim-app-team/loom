---
name: unstructured-ontology-extraction
description: >-
  Designs and validates extraction of ontology candidates and graph facts from
  unstructured or semi-structured documents after source-document-analysis:
  competency questions, parser-first deterministic fields, chunking, open
  extraction on a sample, type consolidation, schema-constrained extraction,
  evidence-grounding gates, entity resolution, and a gold-set evaluation.
  Domain-agnostic. Use when moving from a document analysis report to an
  extraction spec, tuning LLM extraction prompts, or measuring extraction
  quality before ingest into a graph store.
---

# Unstructured ontology extraction

`source-document-analysis` 프로파일(단위 표·우선순위표)을 받아 **온톨로지 후보**와 **추출 명세 + 품질 검증**까지 만든다. `ontology.yaml`·catalog는 쓰지 않는다(그건 `ontology-authoring` · `store-catalog-authoring`). 근거와 업계 사례: [reference.md](reference.md).

## 원칙

1. **질문이 스키마를 이끈다.** 타입은 "이 그래프로 답해야 할 질문(CQ)"에서 나온다. 문서에 있다고 전부 타입으로 만들지 않는다.
2. **파서 먼저, LLM은 마지막.** 의미 태그·고정 서식·표에서 나오는 값은 결정적으로 뽑는다. **숫자·날짜·식별자는 LLM이 만들지 않는다.** LLM은 서술문에 암시된 관계에만 쓴다.
3. **모든 사실은 근거를 가진다.** 추출 결과는 (문서 ID, 장/청크 ID, 원문 인용)을 달고, 인용이 해당 청크에 **글자 그대로** 있어야 통과한다.
4. **LLM에게 ID를 묻지 않는다.** 이름만 받고, ID는 결정적 키(고유번호·등록번호)나 사전으로 붙인다. 못 붙이면 미해결로 표시한다(추측 금지).
5. **정밀도를 먼저 잡고 재현율은 측정으로 본다.** 필터는 정밀도를 올리지만 재현율을 깎는다 — 둘 다 gold set으로 수치화해 트레이드오프를 기록한다.
6. **스키마는 전 유형에서, 구현은 우선순위 순으로.** 타입 발견(1·2·4~6단계)은 프로파일 단위 표의 전 유형(미발생·원본 미제공 제외)을 본다. 결정적 매핑·제약 추출·게이트·ER·평가(3·7~10단계)는 우선순위표 순서로 유형을 늘려 간다.
7. **현재 온톨로지에 맞춰 사후 짜맞추지 않는다.** 개방 추출에서 나온 후보를 먼저 보고, 기존 온톨로지와의 정렬은 정규화 단계에서 한다.

## 절차

```
- [ ] 1. 입력 고정: 프로파일 단위 표(전 유형)·우선순위표·추출 경로·표본 manifest
- [ ] 2. CQ 작성: 질문 → 필요한 개체·관계·속성
- [ ] 3. 결정적 층 설계: 코드·표 → fields 매핑, 검증 규칙
- [ ] 4. 청킹 설계: 장·표 단위, 크기, 출처 ID
- [ ] 5. 개방 추출 표본: LLM 경로 청크에서 후보 타입 발견
- [ ] 6. 정의·통합: 타입(5~8개 목표)·관계 정의, 동의어 병합, 재사용
- [ ] 7. 스키마 제약 추출: 정해진 어휘로만, 근거 인용 필수
- [ ] 8. 게이트: 인용·적합도·타입·결정 값 교차검증
- [ ] 9. 개체 통합(ER): 결정적 키 → 후보 클러스터 → LLM 판정
- [ ] 10. gold set 평가 + 사람 검수 → 보고서
```

**1. 입력 고정** — 프로파일 단위 표의 전 유형을 대상으로, 유형(서식 코드)별로 경로(결정적/LLM/표 유지/제외)와 대표 문서 ID를 표로 고정한다. 경로가 섞인 유형은 장 단위로 쪼갠 행으로 둔다. 각 행에 우선순위표 순위를 붙여 3·7~10단계 순서로 쓴다.

**2. CQ 작성** — 실제 사용자 질문(MCP 질의 예시·분석가 요구)에서 시작해 CQ를 10~30개 쓴다. 각 CQ는 그래프 질의(Cypher)로 직접 표현 가능해야 하고, 기대 답 1개 이상을 문서 한 곳에서 찾아 짝지어 둔다. CQ가 필요로 하지 않는 타입은 후보에서 뺀다. 형식: [reference.md#cq-표](reference.md#cq-표).

**3. 결정적 층** (우선순위 순) — 의미 태그 코드→속성, 표 열→속성 매핑을 유형별 표로 쓴다. 값은 원천이 준 정규화 속성(날짜·열거 코드)을 우선한다. 검증: 합계·비율 교차검산, 필수 키 존재율. 이 층의 출력은 LLM 없이 재현 가능해야 한다.

서식별 코드·라벨 목록은 번들 스크립트로 뽑는다(읽을 필요 없음):

```bash
.venv/bin/python skills/unstructured-ontology-extraction/scripts/code_inventory.py data/<source>/raw/<dir> \
  --group-re '<서식 코드 정규식(그룹1)>' [--manifest <manifest.tsv> --id-col <doc_id열> --group-col <유형열>] \
  --groups <서식1,서식2> --jsonl data/<source>/reports/code-inventory.jsonl
```

- 출력: 서식별 `code · label · docs(출현 문서/표본) · examples`, 코드 없는 행 라벨(표 파싱 후보).
- `label`은 같은 행의 앞 칸. 없으면 윗줄 머리글의 같은 열을 `[열]` 표시로 쓴다 — 다단 머리글에서는 틀릴 수 있으니 원문으로 확인한다.
- 표본이 서식당 1~2건이면 `docs`가 출현율을 대표하지 못한다. 매핑 확정 전 표본을 늘린다.

**4. 청킹** — 장(섹션) 경계에서 나누고 **표는 하나의 원자 청크**로 둔다(행·열 관계 보존). 청크마다 `doc_id · section_id · chunk_id`를 붙인다. 크기 상한은 모델 컨텍스트에서 정하되 초기값 2K 토큰 안팎(FinReflectKG). 서식·확인서·면책 장은 제외 목록에 둔다.

**5. 개방 추출 표본** — LLM 경로 청크를 **전 유형에서 층화**로 뽑아(유형당 10~20청크, 무작위) 스키마 없이 (주어, 관계, 목적어) + 타입 + 정의를 뽑는다. 이 단계의 출력은 후보일 뿐이다. 호출 수·비용을 기록한다.

**6. 정의·통합**
- 후보 타입·관계마다 **한 문장 정의**를 쓴다(EDC의 Define).
- 동의어·과분할을 합쳐 개체 타입 5~8개 수준으로 줄인다(너무 많으면 같은 개체가 청크마다 다른 타입을 받는다).
- 합치기 전에 기존 표준 어휘·기존 테넌트 온톨로지 재사용 가능성을 확인한다.
- CQ와 연결되지 않는 타입은 보류. 각 관계에 **도메인·레인지**(허용 from/to 타입)를 적는다.
- 산출: [온톨로지 후보](../README.md#2-온톨로지-후보) 형식(엔티티·관계·이벤트·그래프 밖·식별 연결·기존 온톨로지 gap) + 정의 문장. `ontology-authoring`으로 넘긴다.

**7. 스키마 제약 추출** (우선순위 순) — 확정(또는 제안) 어휘로 다시 추출한다.
- 개체 목록 → 관계 목록의 2단계로 나눈다(일관성↑).
- 관계 어휘를 스키마 술어로 **제한**하고, 해당 없으면 `NONE`을 허용한다.
- 타입별로 프롬프트를 분리해(해당 타입 필드만) 컨텍스트를 작게 유지한다.
- 출력 스키마: `subject, subject_type, predicate, object, object_type, evidence_quote, chunk_id` (JSON 강제).

**8. 게이트**(전부 통과해야 적재 후보)

| 게이트 | 규칙 | 실패 처리 |
|--------|------|-----------|
| 인용 | `evidence_quote`가 `chunk_id` 본문에 공백 무시하고 그대로 존재 | 폐기 |
| 적합도 | 술어가 스키마에 있고 주어·목적어 타입이 도메인·레인지에 맞음 | 폐기/재질의 |
| 결합 존재 | 주어·관계·목적어가 같은 인용 구간에 공존 | 폐기 |
| 결정 값 | 숫자·날짜·ID가 결정적 층 값과 일치 | 결정적 값 우선, 충돌 기록 |
| 신뢰도 | 다중 프롬프트 합의 또는 인용 명시성 낮음 | 검수 대기 큐 |

**9. 개체 통합** — 순서를 지킨다: ① 결정적 키(고유번호·등록번호·종목코드)로 병합 ② 이름 정규화(법인 형태 표기·공백) 후 **완전 일치** ③ 남은 것만 임베딩 클러스터(수백 단위) → LLM 판정. 의미가 비슷하지만 다른 개체를 합치지 않도록 "다르면 분리" 지시를 넣는다(예: 유사 이름 법인·동명이인). 불확실하면 병합하지 않고 `PendingReview`에 둔다.

**10. 평가**
- gold set: 유형별 청크 30~50개를 사람이 전수 라벨(트리플 + 인용). 정답 불완전성(gold에 없는 정당한 사실)을 허용하는 검수 절차를 둔다.
- 지표: 트리플 정밀도·재현율·F1(주어·관계·목적어 모두 맞아야 정답), 주어/목적어 환각률(근거 인용에 없는 비율), 온톨로지 적합도, 개체 통합 정밀도, 청크당 비용.
- 사람 검수는 (a) 게이트 경계(신뢰도 낮음) (b) 신규 타입 (c) 병합 판정 불확실에만 쓴다. 전수 검수는 하지 않는다.
- 목표치는 gold로 보정한다. 초기 가이드: 인용 일치 100%(필수), 온톨로지 적합도 0.9 이상, 환각률 0.2 미만(Text2KGBench 보고 수준을 참고치로만 사용).

## 산출물

`data/<source>/reports/<source>-extraction.md` (로컬 전용) — 섹션: 입력 고정 표 · CQ 표 · 결정적 층 매핑 · 청킹 정책 · 온톨로지 후보(6단계) · 추출 프롬프트 요약 · 게이트 결과 · gold 평가 · 비용 · 열린 질문.  
gold·프롬프트·스키마 파일은 `data/<source>/gold/`, `data/<source>/prompts/`에 두고, 회귀 테스트용 최소 fixture만 `pipeline/tests/fixtures/<source>/`로 승격한다.

## 이 저장소와의 접점

skill은 결정·측정만 한다. 확정된 결과는 아래로 넘기고 skill 산출물을 런타임이 직접 읽지 않게 한다.

| 결과 | 넘기는 곳 |
|------|-----------|
| 타입·관계·키·`extract_hints`(정의·별칭·예시) | `ontology-authoring` → `ontology.yaml` → compiler `extract_schema` |
| 결정적 매핑(코드·표 열 → 속성) | Hydra 스토어 `tenants/<id>/stores/<store_id>/catalog.yaml` `mappings` (결정 2026-12-18) — `store-catalog-authoring`. 키 구조·compiler 산출물은 ROADMAP 미결정 「문서 매핑의 모양」 |
| 프롬프트 틀(2단계·JSON·인용 필수) | Pipeline `LlmExtractor` 어댑터 코드. 도메인 내용은 틀에 넣지 않고 `extract_schema`에서 채운다 |
| 게이트 규칙 | Pipeline normalize/가드 코드(도메인 무관). 인용 게이트는 근거 필드 결정 후 — ROADMAP 미결정 「추출 근거 필드」 |
| ER 밴드 임계값 | gold로 다른 값이 필요하면 ROADMAP 결정 로그 → `pipeline.er` 상수 |
| gold 최소 셋 | `pipeline/tests/fixtures/<source>/` 회귀 테스트 |

- 결정적 층 → Hydra ingest `fields`, LLM 층 → ingest `text`(장 단위 청크). 출처 ID는 `source_id`에 담는다.
- 정밀도 게이트를 통과하지 못한 후보는 `:PendingReview`로 보낸다.
- 온톨로지의 `extract_hints.aliases`·`search_hints`는 7단계 프롬프트와 9단계 이름 정규화의 입력이다. 힌트를 바꾸려면 `ontology-authoring`을 거친다.
- 속성 타입은 ontology 스키마가 허용하는 범위(현재 `string`)를 따른다. 필요한 타입이 더 있으면 열린 질문에 기록하고 임의로 우회하지 않는다.
- 같은 사실이 정형 API로 이미 관계형 스토어에 있으면(예: 지분·임원) 정본 위치를 먼저 정하고 중복 추출 여부를 결정한다.
