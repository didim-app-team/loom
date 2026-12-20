# skills/

에이전트 skill 정본. Cursor는 `.cursor/skills` → 이 디렉터리 심볼릭 링크로 읽는다.

| 경로 | 용도 | 상태 |
|------|------|------|
| `source-db-analysis/` | 관계형 원천 읽기 전용 분석 → 온톨로지 후보 + 적재 명세 (도메인 무관) | 초안 |
| `source-document-analysis/` | 문서 원천 프로파일링: 유형 체계·건수·층화 표본·형식/식별자 측정(`scripts/doc_profile.py`)·추출 경로 → 우선순위표 (도메인 무관) | 초안 |
| `unstructured-ontology-extraction/` | 문서 프로파일 이후: CQ·결정적 층(`scripts/code_inventory.py`)·청킹(`scripts/chunk_plan.py`)·개방 추출(`scripts/open_extract.py`)·타입 통합·스키마 제약 추출+근거 게이트(`scripts/schema_extract.py`)·개체 통합(`scripts/er_resolve.py`)·gold 평가(`scripts/gold_eval.py`)로 추출 명세와 온톨로지 제안 작성 (도메인 무관) | 초안 |
| `ontology-authoring/` | 후보·추출 어휘 → `tenants/<id>/ontology.yaml` **제안**(스키마 제약 맞춤, `scripts/onto_check.py`로 구조·어휘 정합·CQ 충족 검사, 채택 영향 목록). 채택은 사용자 승인 후 | 초안 |
| `store-catalog-authoring/` | 채택 온톨로지 → 스토어 배치: 타입×스토어 결정, 원천을 타입당 view로 맞춤(파이프라인), `catalog.yaml`(hosts·mappings·핀), 3층 검증(컴파일 → 원천 데이터 `scripts/catalog_check.py` → 백엔드 업로드·CQ) | 초안 |

흐름: `source-document-analysis` (프로파일·우선순위) / `source-db-analysis` (프로파일 + 후보) → `unstructured-ontology-extraction` (비정형 추출 명세·품질 검증) → `ontology-authoring` (Canonical) → `store-catalog-authoring` (스토어 배치). 정형(DB) 원천만 있으면 추출 skill은 건너뛴다.

제약: 분석·추출 skill은 `ontology.yaml`·catalog를 쓰지 않는다. 온톨로지 skill은 `backend`/`source_mapping`/`hosts`를 쓰지 않는다. 테넌트 skill은 논리 타입 정의를 쓰지 않는다. 빈 SKILL stub을 만들지 말고, 착수 시 `SKILL.md`와 함께 둔다.

정본 YAML: `tenants/<id>/ontology.yaml` · `tenants/<id>/stores/`. 스키마 규칙: [tenants/DESIGN.md](../tenants/DESIGN.md). 결정적 산출물은 `compiler/`.

## 산출물 형식

위치: `data/<source>/reports/` (로컬 전용, git 제외) — 문서 `<source>-profile.md`, DB `<source>-db.md`, 추출 `<source>-extraction.md`. 원본은 `data/<source>/raw/`에 두고 보고서에는 경로만 적는다.

### 1. 원천 프로파일

`source-document-analysis` · `source-db-analysis`. 단위 = 문서 유형 또는 테이블.

```markdown
# <source> 프로파일 (<documents|db>)

## 요약
범위 · 표본 방식 · 호출 수 · 핵심 발견 3줄

## 사용 목적
3~5줄 (우선순위 근거)

## 단위 표
| 단위 | 건수/행 수 | 형식·크기 | 구조(장·코드·키) | 식별자 존재율 | 추출 경로 | 난이도 |

## 우선순위표 (구현·적재 순서 — 스키마 범위 아님)
| 순위 | 단위 | 건수 | 목적 관련도(근거) | 난이도 | 대표 문서/테이블 |

## 식별·중복·정정
## 받지 못한 것 (오류 코드·사유)
## 열린 질문
```

### 2. 온톨로지 후보

`source-db-analysis`(6~8단계) · `unstructured-ontology-extraction`(6단계).

```markdown
## 엔티티 후보
| 이름 | 원천 용어 | 식별 키 후보 | 주요 속성(타입) | 증거 | 확신 |

## 관계 후보
| 이름 | from → to | 카디널리티 | 속성 | 증거 | 확신 |

## 이벤트·값 후보
| 이름 | 참여 개체 | 시각 | 값 | 증거 |

## 그래프 밖에 둘 것
| 대상 | 이유 (대량 수치·로그 등) | 권장 저장소 |

## 식별 연결
| 엔티티 | 키 | 커버리지 | 이름만 연결되는 경우 |

## 기존 온톨로지 gap
| 후보 | 현재 온톨로지 | 제안 (추가/보류/제외) |

## 열린 질문
```

- `증거`: DB는 테이블.컬럼·쿼리·수치, 문서는 유형·문서 ID·장 코드/의미 태그.
- `확신`: 높음(선언·전수 확인) / 중간(표본) / 낮음(추정).
