# 업계 사례와 근거

조사일 2026-12-18. 본문 단계가 어떤 사례에서 왔는지, 어디까지가 근거이고 어디부터가 이 저장소의 설계 판단인지 구분한다.

## 사례 → 단계 대응

| 사례 | 요지 | 반영 단계 |
|------|------|-----------|
| [NeOn-GPT 확장판 (2026)](https://journals.sagepub.com/doi/full/10.1177/22104968261453138) | 요구사항 → CQ → 개념화(SPO) → 형식 모델 → 자동 검증·수리, 온톨로지 재사용 단계 | 2, 6 |
| [Ontogenia](https://arxiv.org/abs/2503.05388) | CQ를 하나씩 모델링·병합, 설계 패턴 재사용, 반복 재평가 | 2, 6 |
| [CQ를 문서 페이지별로 생성하는 멀티에이전트 접근 (2026)](https://arxiv.org/html/2604.23090) | CQ를 질의로 바로 검증 가능한 형태(질문 + 기대 답)로 고정, 페이지 단위로 근거 연결 | 2 |
| [EDC: Extract–Define–Canonicalize](https://arxiv.org/abs/2404.03868) | 개방 추출 → 스키마 요소 정의 생성 → 정의 임베딩으로 정규화(목표 스키마 정렬 시 과일반화는 LLM이 거부) | 5, 6, 7 |
| [GraphRAG 자동 프롬프트 튜닝](https://microsoft.github.io/graphrag/prompt_tuning/auto_prompt_tuning/) / [실무 가이드](https://graphrag.xinbetween.com/chapters/28-frameworks-in-practice.html) | 코퍼스 표본으로 도메인·엔티티 타입·예시 프롬프트 생성. 발견된 타입은 과분할되기 쉬워 5~8개로 통합 권장 | 5, 6 |
| [Neo4j 스키마 가이드 추출](https://neo4j.com/docs/neo4j-graphrag-python/current/user_guide_kg_builder.html) | 노드·관계 타입 + 패턴(허용 트리플)을 주고 추출, 스키마 자동 추출/FREE 모드 선택 | 6, 7 |
| [AutoSchemaKG (ACL 2026)](https://aclanthology.org/2026.acl-long.942/) | 사전 스키마 없이 트리플 추출 후 개념화로 타입 유도(사람이 만든 스키마와 의미 정렬 92%), 개체·사건·사건간 3단계 | 5, 6 |
| [OntoGPT / SPIRES](https://github.com/monarch-initiative/ontogpt/) | 모델에게 ID를 묻지 않고 이름만 받아 온톨로지에 접지, 못 하면 미해결 표시. 클래스 하나씩 프롬프트해 컨텍스트 소형화 | 4(원칙), 7, 9 |
| [FinReflectKG](https://arxiv.org/abs/2508.17906) | 표 원자 청크 + 섹션 경계 분할(2048 토큰), 사전 스키마, 단일/다중/반성 에이전트 추출 | 4, 7 |
| [파서 우선·LLM 후순위 10-K 그래프](https://akkonrad.medium.com/parser-first-llm-second-building-a-10-k-knowledge-graph-in-neo4j-d36cabedd43d) / [Red Hat 사례](https://developers.redhat.com/articles/2026/07/22/how-we-built-agentic-graphrag-financial-disclosures) | XBRL 숫자·표·섹션·자회사 목록은 결정적, LLM은 서술문 관계에만. 인용 글자 일치 게이트(595건 중 584 통과), 외부 수치와 교차검증 | 원칙 2·3, 3, 8 |
| [KGGen](https://arxiv.org/html/2502.09956v2) | 개체 추출 → 관계 추출 2단계, 임베딩 클러스터(128개 단위) + LLM 중복 판정, 유사하지만 다른 개체 병합 금지 지시 | 7, 9 |
| [스키마 제약 평가 (LREC 2026)](https://aclanthology.org/2026.kallm-1.21.pdf) | 개체 F1 최고 84.0% 대비 트리플 F1 39.9%까지 하락, 환각 트리플이 주된 오류, gold 불완전성 | 10 |
| [온톨로지 인식 프롬프팅 (SEMANTiCS 2026)](https://papers.dice-research.org/2026/SEMANTiCS_Ontology_Aware_KGC/public.pdf) | 관계 어휘를 온톨로지 술어로 제한 + 인용에 관계가 명시된 경우만 수용 + 교차 프롬프트 합의. 환각률 0.2 미만, 적합도 0.9 이상 | 7, 8 |
| [PERSEUS](https://ceur-ws.org/Vol-4246/llms4kgoe-5.pdf) | 검증 필터로 정밀도 64.5%→75.5%, 재현율 74.2%→57.2% (트레이드오프) | 원칙 5, 10 |
| [LLM+HITL KG 검증 (2025)](https://doi.org/10.1016/j.ipm.2025.104145) | LLM 검증으로 정밀도 최대 +12%·재현율 하락, 사람+LLM 혼합이 F1 최대 +5% | 10 |

## 해석상 주의

- 위 수치는 각 논문의 벤치마크(Text2KGBench, CaRB, CS-KG 등)에서 나온 값이다. **한국어 공시에서 같은 값이 나온다는 근거는 아니다.** 목표치는 반드시 이 저장소의 gold로 보정한다.
- "타입 5~8개"는 GraphRAG 실무 가이드의 권고이며 규칙이 아니다. 기준은 CQ를 답하는 데 필요한 최소 어휘다.
- 2026년 자료 일부는 프리프린트·워크숍 논문이다. 방법 아이디어는 반복 확인되지만 개별 수치는 재현 전까지 참고만 한다.

## CQ 표

| ID | 질문(자연어) | 필요한 개체·관계·속성 | 기대 답(예) | 근거 문서·위치 | 결정적/LLM |
|----|-------------|----------------------|------------|----------------|------------|
| CQ-01 | 지난 분기 A사의 5% 이상 보유자는 누구이고 얼마나 보유하나? | Person\|Org, HOLDS_STAKE(비율·기준일), Org | (이름, 비율) 목록 | 지분 서식 코드 | 결정적 |

규칙: 질문은 그래프 질의로 번역 가능해야 한다. "기대 답"은 실제 문서에서 확인한 값이다. 문서에서 답을 못 찾는 CQ는 원천 부족으로 기록한다.

## 추출 명세 표(유형별)

| 서식(유형) | 층 | 대상(장·표·코드) | 산출 | 검증 |
|-----------|----|------------------|------|------|
| 예: 서식 A | 결정적 | 코드 `X`,`Y` | 속성 `p`,`q` | 합계 교차검산 |
| 예: 서식 A | LLM | 장 `S-1` 서술 | 관계 R(근거 인용) | 인용 일치·적합도 |

## gold set 형식

```jsonl
{"chunk_id": "...", "triples": [{"s": "...", "s_type": "...", "p": "...", "o": "...", "o_type": "...", "quote": "..."}], "annotator": "...", "notes": "gold에 없던 정당한 사실은 검수 후 추가"}
```
