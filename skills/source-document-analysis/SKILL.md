---
name: source-document-analysis
description: >-
  Samples a document source across its full type taxonomy, detects format
  (container, encoding, markup, sections, semantic tags), inventories what each
  document type states, and decides an extraction path per type (deterministic
  fields vs LLM text vs skip). Domain-agnostic. Use before ontology authoring
  or Hydra ingest design when a source is filings, reports, contracts, web
  pages, or other documents.
disable-model-invocation: true
---

# Source document analysis

문서 원천을 유형 체계 전체로 표본 추출·분석해 온톨로지 후보와 유형별 추출 경로를 만든다. `ontology.yaml`·catalog는 쓰지 않는다.

## 원칙

- **현재 온톨로지·키워드로 표본을 고르지 않는다.** 원천이 제공하는 유형 체계(대분류→상세→제목 변형)를 끝까지 펼친 뒤 층화 추출한다. 기존 온톨로지와의 비교는 마지막에만.
- 원천의 선언(메타 charset·확장자·문서명)을 믿지 말고 실제 바이트로 확인한다.
- API 한도·이용약관을 지킨다. 호출 수를 기록한다. 원본은 저장소 밖(gitignore된 `data/`)에 둔다.

## 절차

```
- [ ] 1. 유형 체계 확보 (공식 코드표 전체 + 제목 변형)
- [ ] 2. 층화 표본 + manifest
- [ ] 3. 형식 감지
- [ ] 4. 유형별 내용 인벤토리
- [ ] 5. 유형별 추출 경로 결정
- [ ] 6. 식별·중복·정정 규칙
- [ ] 7. 기존 온톨로지와 gap → 보고서
```

**1. 유형 체계** — 공식 문서(가이드·코드표)에서 전체 목록을 가져와 출처와 함께 적는다. 코드 아래 제목으로만 갈리는 하위 유형이 있으면 제목 정규화 규칙(정정 접두사·기간 접미사 제거 등)을 정하고 하위 유형으로 센다. 폐지·미사용 유형은 표시만 한다.

**2. 층화 표본**
- 최근 기간에서 유형마다 하위 유형이 다른 문서 1~2건, 발생량이 큰 유형은 더 넓게(예: 8건).
- 당일분은 원본이 늦게 생성될 수 있다 → 하루 이상 지난 문서를 우선.
- manifest(TSV): `type · subtype · doc_id · title · status(ok/오류코드) · path`. 받지 못한 유형도 남긴다.

**3. 형식 감지** (문서마다)

| 항목 | 확인 |
|------|------|
| 컨테이너 | ZIP/단일 파일, 멤버 수·이름 인코딩 |
| 인코딩 | 실제 디코딩 성공 여부 (선언과 불일치 기록) |
| 마크업 | 원천 고유 XML 스키마 / HTML / PDF / 평문 |
| 크기 | 태그 제거 후 글자 수 |
| 구조 | 장·절 코드(목차 ID), 표 수 |
| 의미 태그 | 셀·필드에 붙은 코드 속성 수와 예시 |

**4. 내용 인벤토리** — 유형마다 "이 문서가 진술하는 것"을 원천 용어 그대로 적는다: 등장 개체(조직·인물·상품·자산 …), 개체 간 관계, 사건(무엇이·언제·누가), 값(금액·비율·수량·기간), 각 항목의 위치(장 코드·표·의미 태그).

**5. 추출 경로**

| 경로 | 조건 | Hydra ingest |
|------|------|--------------|
| 결정적 | 의미 태그·고정 서식 표 | `fields` |
| LLM | 서술형·비정형 표 | 장 단위 `text` 청크 |
| 표 유지 | 대량 수치(재무표 등) | 그래프 아님 → 관계형 스토어 |
| 제외 | 서식·안내·중복 | — |

한 유형에 경로가 섞이면 장 단위로 나눠 적는다.

**6. 식별·중복** — 문서 ID, 같은 문서가 여러 유형에 잡히는지, 정정·첨부·철회 관계, 문서 안에 있는 개체 키(등록번호·코드)와 이름만 있는 경우를 구분.

## 보고서

공통 후보 형식은 [../README.md](../README.md#분석-산출물-공통-형식). 추가로 문서 전용 섹션:

- 유형 체계 표 (코드 · 이름 · 표본 수 · 수신 상태 · 형식 묶음)
- 유형별 추출 경로 표
- 받지 못한 유형과 사유
