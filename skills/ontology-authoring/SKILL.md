---
name: ontology-authoring
description: >-
  Turns ontology candidates and extraction vocabulary (from source-db-analysis
  or unstructured-ontology-extraction) into a tenant Canonical ontology.yaml
  proposal that satisfies the loom schema constraints, checks it against the
  extraction vocabulary and the competency questions, and lists what adopting it
  would break. Use when a tenant needs a new or extended ontology.yaml, after the
  extraction skill's candidate report and gold evaluation exist.
---

# ontology-authoring

추출·분석 skill의 **후보와 어휘**를 `tenants/<id>/ontology.yaml` **제안**으로 옮긴다. 스키마 규칙의 정본은 [tenants/DESIGN.md](../../tenants/DESIGN.md)이고 여기에 복사하지 않는다. 쓰지 않는 것: `backend`·`source_mapping`·`hosts`(→ `store-catalog-authoring`).

## 원칙

- **CQ가 수용 기준이다.** 타입·관계·속성은 2단계 CQ가 요구하는 것만 넣는다(없으면 넣지 않는다). 후보 보고서의 "보류"·"그래프 밖" 항목은 되살리지 않는다.
- **제안과 채택을 나눈다.** 제안은 `data/<source>/reports/ontology-proposal.yaml`(로컬)에 쓴다. `tenants/<id>/ontology.yaml`은 사용자 승인 뒤에만 바꾼다(스토어 catalog 핀·compiler goldens·ARCHITECTURE §3 예제가 같이 바뀐다).
- **변경 이유를 남긴다.** 제안의 각 추가·삭제·이름 변경에 근거(CQ 번호 또는 추출 gold 발견)를 주석으로 단다. LLM이 임의로 용어를 바꾸지 않았는지 사람이 추적할 수 있어야 한다([OntoChat](https://yihangzhao.com/ontochat-tist2026.pdf) 사용자 평가에서 나온 요구, [IDEA2](https://arxiv.org/html/2604.01344v1)의 CQ 검수·이력 방식과 같은 취지).

## 절차

**1. 입력 모으기.** 후보 보고서(엔티티·관계·그래프 밖·식별 연결·gap), 7단계 어휘 `prompts/schema-vN.json`, 10단계 gold 평가의 발견, 현재 `tenants/<id>/ontology.yaml`. 입력이 없으면 해당 분석·추출 skill부터 한다.

**2. 스키마 제약에 맞추기.** 후보를 그대로 쓰면 컴파일되지 않는 곳이 생긴다. 아래를 순서대로 푼다.

| 제약 (tenants/DESIGN.md) | 흔한 충돌 | 기본 처리 |
|---|---|---|
| 관계 `from`/`to`는 **엔티티 하나** | 주체가 Person·Organization 둘인 관계(지분 보유, 이벤트 참여) | 도메인별로 관계를 나누고(`HOLDS_STAKE`·`PERSON_HOLDS_STAKE`) `extract_hints.aliases`에 추출 어휘 이름을 둔다. 대안(공통 상위 타입, `from` 목록 허용)은 compiler 변경이 필요하므로 사용자 결정 |
| 관계 이름 테넌트 내 유일 | 위 분할 이름 | 접두어는 주체 타입(`PERSON_`·`ORG_`) |
| 속성 타입 `string\|int\|float\|bool` | 날짜·열거 | 날짜는 ISO `string`, 열거는 `string` + `extract_hints.<prop>_values`(compiler는 검사하지 않는다) |
| 엣지는 `(type, from id_keys, to id_keys)`당 1개 | 같은 인물의 여러 직책·임기, 같은 회사의 두 role | 최신 값 속성으로 덮이는 것을 감수하거나 이벤트 노드로 올린다. **이력이 CQ에 있으면 이벤트로** |
| `id_keys`는 비어 있지 않은 필수 스칼라 | 이름만 나오는 인물, 키 없는 외국 법인 | 합성 `ext_id`(`이름\|생년월`, 정규화 이름)를 규칙과 함께 주석으로 적는다. 복합 키 대신 합성이 교차 조인에 단순하다 |
| 이름 정규식·예약어 | `store_id` 등 | `onto_check.py`가 잡는다 |

**3. 추출 어휘와 맞추기.** 7단계 어휘의 모든 타입·관계(도메인×레인지)·속성·role이 온톨로지에 자리가 있어야 한다. 없으면 어휘를 고치지 말고 **온톨로지 쪽 변경 또는 추출 skill 7단계 재실행**을 제안한다(둘 중 하나는 사람이 정한다).

**4. CQ 수용 검사.** 각 CQ에 필요한 `엔티티`·`관계`·`엔티티.속성` 목록을 `data/<source>/gold/cq-paths.json`에 적고(그래프 밖으로 정한 CQ는 `null`) 도구로 검사한다.

```bash
.venv/bin/python skills/ontology-authoring/scripts/onto_check.py data/<source>/reports/ontology-proposal.yaml \
  --schema data/<source>/prompts/schema-vN.json --cq data/<source>/gold/cq-paths.json
```

세 검사: ① 구조(`compiler.validate.validate_ontology`) ② 어휘 정합 ③ CQ 충족. 실패하면 제안을 고치고 다시 돌린다. 충족이 목적이 되어 CQ에 없는 속성을 늘리지 않는다.

**5. 채택 영향 목록.** 제안으로 `ontology.yaml`을 바꾸면 깨지는 것을 적는다: 삭제·이름 변경된 타입/관계를 쓰는 store catalog `hosts`·`mappings`, `ontology_version` 핀(catalog 전부), compiler goldens, `tenants/check_ontology_alignment.py`와 ARCHITECTURE §3 예제, 파이프라인 테스트. 이 목록과 함께 사용자에게 채택 여부를 묻는다.

**6. 채택(승인 후).** `ontology_version` bump(관계 삭제·이름 변경은 minor 이상) → `tenants/<id>/ontology.yaml` 교체 → catalog 핀·매핑 갱신(`store-catalog-authoring`) → `compiler`·`pipeline` 테스트·정합 스크립트 통과까지 확인한다.

## 산출물

- `data/<source>/reports/ontology-proposal.yaml`(로컬) + 보고서 「온톨로지 제안」 절: 결정 표(제약 충돌과 선택), CQ 충족 결과, 채택 영향, 열린 질문.
- 승인 후 `tenants/<id>/ontology.yaml`.
