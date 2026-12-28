---
name: ontology-extract
description: >-
  Reads structured or unstructured sources and the current loom ontology,
  then proposes domain types, mappings, and evidence. Does not write the
  canonical ontology. Use when extracting ontology candidates or mapping drafts.
---

# ontology-extract

정형·비정형 원천에서 상향 후보와 하향 온톨로지·매핑 **제안**을 만든다. 정본은 사용자 승인 후에만 HTTP API로 반영한다.

## 입력

- 원천: CSV/JSON 등 정형, 문서·텍스트 등 비정형
- 현재 정본: MCP Resource `loom://tenants/{tid}/ontology`, stores, schema, mapping, ingest-spec
- `revision`이 필요하면 HTTP GET을 쓴다. Resource 본문에는 `revision`이 없다
- 사용자 CQ (있으면)

추출을 시작할 때 정본 URI를 다시 `resources/read`한다. 본문만 바뀌면 `list_changed`가 오지 않을 수 있다.

## 출력

로컬 제안만 만든다. 정본 URI를 직접 PUT하지 않는다.

- 엔티티·관계 후보 표 (이름, 키, 속성, 증거, 확신)
- 기존 온톨로지 gap (추가/보류/제외)
- `ontology` 제안 JSON. 현재 본문과 다르면 `ontology_version`을 올린다
- 스토어별 mapping 초안. `property_map`만 쓰고 도메인 `id_keys`는 모두 넣는다
- `/validate` 결과 요약
- 열린 질문

## 원칙

1. CQ가 있으면 질문에 필요한 타입만 제안한다.
2. 정형 키·코드·표 값은 `scripts/profile_tabular.py`가 읽는다. 숫자·날짜·식별자를 모델이 만들지 않는다.
3. 비정형 값은 원문 인용을 남긴다. `scripts/check_quotes.py`를 통과한 것만 남긴다.
4. 모델에게 식별자를 묻지 않는다.
5. 기존 온톨로지에 맞추려고 후보를 먼저 버리지 않는다.
6. ingest-spec이 있으면 외부 적재용 매핑 참고로만 읽는다.
7. 스냅샷에 없는 스토어 이름은 후보로 남겨도 된다. `/validate` warning은 보여 주고 error만 고친다.

## 절차

1. 원천 종류를 가른다.
2. 현재 정본 Resource를 다시 읽는다.
3. 정형이면 `scripts/profile_tabular.py`로 스키마·키·샘플을 읽는다.
4. 비정형이면 표본을 읽고 `scripts/check_quotes.py`를 통과한 인용만 남긴다.
5. 하향 온톨로지 제안과 스토어 매핑 초안을 만든다.
6. `POST /api/tenants/{tid}/validate`에 `{ "ontology", "mappings" }` 초안을 넣어 저장 없이 검증한다.
7. error가 있으면 제안을 고치고 6을 반복한다.
8. 사용자에게 채택 여부를 묻는다. 승인되면 `PUT` ontology/mapping에 `If-Match`를 붙인다.
