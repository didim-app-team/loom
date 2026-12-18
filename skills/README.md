# skills/

에이전트 skill 정본. Cursor는 `.cursor/skills` → 이 디렉터리 심볼릭 링크로 읽는다.

| 경로 | 용도 | 상태 |
|------|------|------|
| `source-db-analysis/` | 관계형 원천 읽기 전용 분석 → 온톨로지 후보 (도메인 무관) | 초안 |
| `source-document-analysis/` | 문서 원천 유형 체계 층화 표본·형식·추출 경로 분석 → 온톨로지 후보 (도메인 무관) | 초안 |
| `ontology-authoring/` | 테넌트 `ontology.yaml`(`tenants/<id>/ontology.yaml` SSOT) 작성·검증·제안 | 예약 · 미설계 |
| `store-catalog-authoring/` | store catalog·매핑·백엔드 배치 (`tenants/<id>/stores/<store_id>/`) | 예약 · 미설계 |

흐름: `source-*-analysis` (후보) → `ontology-authoring` (Canonical) → `store-catalog-authoring` (스토어 배치).

제약: 분석 skill은 `ontology.yaml`·catalog를 쓰지 않는다. 온톨로지 skill은 `backend`/`source_mapping`/`hosts`를 쓰지 않는다. 테넌트 skill은 논리 타입 정의를 쓰지 않는다. 빈 SKILL stub을 만들지 말고, 착수 시 `SKILL.md`와 함께 둔다.

정본 YAML: `tenants/<id>/ontology.yaml` · `tenants/<id>/stores/`. 스키마 규칙: [tenants/DESIGN.md](../tenants/DESIGN.md). 결정적 산출물은 `compiler/`.

## 분석 산출물 공통 형식

위치: `tenants/<id>/analysis/<source>-db.md` · `tenants/<id>/analysis/<source>-documents.md`. 원본·표본 파일은 저장소에 넣지 않고 경로만 적는다.

```markdown
# <source> 분석 (<db|documents>)

## 요약
범위 · 표본/프로파일 방식 · 호출 수 · 핵심 발견 3줄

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
