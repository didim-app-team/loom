# skills — DESIGN

에이전트 스킬 **내부** 설계. 정본·MCP Resource 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md).

## Commands

```bash
python3 -m venv .venv
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest skills/ontology-extract/tests
.venv/bin/python skills/ontology-extract/scripts/profile_tabular.py skills/ontology-extract/fixtures/people.csv
```

## 역할

정형·비정형 원천을 읽고, 상향 후보와 하향 온톨로지·매핑 **제안**을 만든다. 정본은 사용자 승인 후에만 백엔드 API로 반영한다. 비정형 인스턴스 추출 CLI는 현재 온톨로지에 맞춰 도메인 JSON/CSV를 내고, 저장 없이 검증한다. 그래프 DB에는 쓰지 않는다.

## 예정 폴더

```
skills/
  DESIGN.md
  ontology-extract/
    SKILL.md
    scripts/
      profile_tabular.py     정형 스키마·키·샘플. 숫자·날짜·식별자는 여기서만 읽음
      check_quotes.py        인용이 원문 substring인지 검사
    references/              필요해지면 추출 규칙만. 정본 복사 금지
  instance-extract/          비정형 인스턴스 CLI. 코드가 들어오면 Commands를 보강한다
```

## 스킬

| id | 역할 |
|----|------|
| `ontology-extract` | 원천 프로파일, 후보 타입, 근거, 하향 제안, 매핑 초안 |
| `instance-extract` | 비정형 원천에서 현재 온톨로지 기반 인스턴스 JSON/CSV. CLI dry-run 검증 |

온톨로지 초안과 인스턴스 추출은 입력이 다르다. 초안은 타입을 제안하고, 인스턴스 추출은 이미 있는 온톨로지를 계약으로 쓴다.

MCP Resource `loom://skills/ontology-extract`로 본문을 읽는다. 백엔드는 `LOOM_SKILLS_DIR`에서 같은 파일을 연다.

## 입력

- 원천: 테이블/CSV/JSON 등 정형, 문서·텍스트 등 비정형
- 현재 정본: `loom://tenants/{tid}/ontology`, stores, schema, mapping, ingest-spec
- HTTP로 현재 `revision`이 필요하면 GET ontology/mapping을 쓴다. Resource 본문에는 `revision`이 없다
- 사용자 CQ (있으면)

Resource 본문이 바뀌어도 `list_changed`가 안 올 수 있다. 추출 시작 때 정본 URI를 다시 `resources/read`한다.

## 출력

로컬 제안 산출. 정본 URI를 직접 PUT하지 않는다.

- 엔티티·관계 후보 표 (이름, 키, 속성, 증거, 확신)
- 기존 온톨로지 gap (추가/보류/제외)
- `ontology` 제안 JSON (ARCHITECTURE §4.2). 현재 본문과 다르면 `ontology_version`을 올린 값
- 스토어별 mapping 초안 (ARCHITECTURE §4.5). `property_map`만 쓰고, 도메인 `id_keys`는 모두 넣는다
- `/validate` 결과 요약 (`issues`)
- 열린 질문

읽기용 매핑 초안은 `id_keys`만 있어도 된다. 매핑 초안에 수집까지 포함하면 도메인 `required: true` 속성을 `property_map`에 넣는다.

## 원칙

1. CQ가 있으면 질문에 필요한 타입만 제안한다.
2. 정형 키·코드·표 값은 `scripts/profile_tabular.py`가 읽는다. 숫자·날짜·식별자를 모델이 만들지 않는다. 날짜는 `date`(`YYYY-MM-DD`) 또는 `datetime`(RFC 3339)으로 정규화한다.
3. 비정형에서 뽑은 값은 원문 인용을 남긴다. `scripts/check_quotes.py`가 원문 substring이 아니면 버린다.
4. 모델에게 식별자를 묻지 않는다. 원천 키 또는 규칙으로 붙인다.
5. 기존 온톨로지에 맞추려고 후보를 먼저 버리지 않는다. 정렬은 제안 단계에서 한다.
6. ingest-spec이 있으면 외부 적재용 매핑 참고로만 읽는다. DB 방언을 스킬이 만들지 않는다.
7. 스냅샷에 없는 스토어 이름은 후보로 남겨도 된다. `/validate` warning은 사용자에게 보여 주고, error만 제안을 고친다.

## 절차

1. 원천 종류를 가른다 (정형 / 비정형 / 혼합).
2. 현재 정본 Resource를 다시 읽는다.
3. 정형: `profile_tabular.py`로 스키마·키·샘플을 읽고 후보를 만든다.
4. 비정형: 표본을 읽고 후보를 만든 뒤, `check_quotes.py`를 통과한 것만 남긴다.
5. 하향 온톨로지 제안과 스토어 매핑 초안을 만든다.
6. `POST /api/tenants/{tid}/validate`에 `{ "ontology", "mappings" }` 초안을 넣어 저장 없이 검증한다.
7. error가 있으면 제안을 고치고 6을 반복한다. warning은 목록으로 남긴다.
8. 사용자에게 채택 여부를 묻는다.

## 백엔드와의 경계

읽기: MCP Resource. 필요하면 GET으로 `revision` 확인.
사전 검증: `POST /validate` dry-run.
쓰기: 승인 후 `PUT /api/tenants/{tid}/ontology` 및 mapping API. 온톨로지 PUT과 기존 매핑 PUT에는 `If-Match`를 붙인다. 내용이 바뀐 온톨로지는 bump된 버전으로 보낸다.
질의 검증이 필요하면 이후 `run_cypher`를 쓸 수 있다. 추출 스킬의 1차 범위는 아니다.

## instance-extract

계약 형태와 검증 규칙은 [ARCHITECTURE.md](../ARCHITECTURE.md) §8. 온톨로지 초안 스킬과 코드를 섞지 않는다. 첫 코드가 들어오면 이 파일 `## Commands`에 실행 방법을 적는다.

입력: 비정형 파일, 현재 온톨로지(로컬 문서 또는 GET/MCP 스냅샷).
출력: 도메인 JSON 정본, 같은 내용의 CSV, 검증 `issues[]`.
검증: CLI가 수행한다. 백엔드 `/validate`와 인스턴스 검증 API는 쓰지 않는다.
비책임: 온톨로지 PUT, 그래프 DB 쓰기, 스토어 라벨 rewrite.
