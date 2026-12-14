# ontology — DESIGN

Canonical Ontology **내부** 설계. 컴포넌트 간 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md).

## 역할

git에 둔 YAML이 **논리** 추출·검색 허용 집합의 단일 정본이다. 런타임·테넌트 원천 매핑을 갖지 않는다.

## 디렉터리

```
ontology/
  DESIGN.md
  examples/
    minimal.yaml            # 논리 Canonical 샘플
  tools/                    # 예약 — 자동 생성·관리 도구 (현재 미설계, 코드 없음)
tenants/
  demo/
    catalog.yaml            # backend · sources · mappings (정본 아님)
```

### 향후 도구 (`tools/`) — 미설계

온톨로지 **자동 생성·관리** 도구는 이 트리 아래(`ontology/tools/`)에 둔다. 내부 설계·CLI/API/UI·Commands는 **아직 없음** — 착수 시 이 절과 [ROADMAP.md](../ROADMAP.md)「이후」를 채운다.

예약만 한 제약(설계 전에도 불변):

- 정본은 계속 git의 Canonical YAML이다. 도구는 읽기·제안·작성·검증·export/sync만 하고, HydraDB·DB·UI를 정본으로 삼지 않는다 ([ARCHITECTURE.md](../ARCHITECTURE.md) §1.2).
- `backend` / `source_mapping`은 쓰지 않는다 — `tenants/` catalog 영역.
- 빈 stub·가짜 Commands를 두지 않는다. 첫 코드와 함께 `## Commands`를 채운다.

## YAML 스키마 (논리만)

### 루트

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `ontology_version` | string (semver) | yes | Stage1/Stage2가 공유하는 버전 |
| `entities` | list | yes | 엔티티 타입 정의 |
| `relationships` | list | yes | 관계 타입 정의 |

### entity

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | yes | 전역 유일 타입 id (그래프 라벨) |
| `id_keys` | string[] | yes | 정규화·MERGE 키(순서 고정, 복합 키 가능) |
| `properties` | list | yes | 속성 정의 |
| `properties[].name` | string | yes | |
| `properties[].type` | `string` \| `int` \| `float` \| `bool` | yes | 파일럿에서 `date`/`datetime`/`string[]` 필요 시 ROADMAP에서 확장 |
| `properties[].required` | bool | no | 기본 false. `id_keys` 멤버는 사실상 required |
| `extract_hints` | object | no | Stage1 추출기 힌트 |
| `search_hints` | object | no | Stage2 검색 힌트 |

**넣지 않음:** `backend`, `source_mapping` — [tenants catalog](../tenants/demo/catalog.yaml)로 분리.

### relationship

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | yes | 전역 유일 관계 타입 |
| `from` | string | yes | 시작 entity `name` |
| `to` | string | yes | 끝 entity `name` |
| `properties` | list | no | entity.properties와 동일 형태 |
| `extract_hints` | object | no | |
| `search_hints` | object | no | |

### 불변 규칙

- `id_keys` ⊆ `properties[].name`.
- `relationships[].from` / `to` ∈ `entities[].name`.
- Canonical에 테넌트·DB 특화 필드를 두지 않는다.

## 버전

- `ontology_version`은 논리 버전이다.
- 변경: YAML PR → compiler(+테넌트 catalog) → 산출물 → Pipeline/MCP 재배포.

## `pending_review`와의 관계

ontology는 저장소를 갖지 않는다.  
`unknown_type` / `unknown_relationship` 승인 시에만 이 YAML을 확장·bump한다.  
`validation_failure`는 온톨로지 수정이 아니라 추출/보정 경로다 — [pipeline/DESIGN.md](../pipeline/DESIGN.md).

## 샘플

- 논리 골격: [examples/minimal.yaml](examples/minimal.yaml)
- 테넌트(Hydra 예): [../tenants/demo/catalog.yaml](../tenants/demo/catalog.yaml)

## Commands

(코드 없음 — 구현 마일스톤에서 추가)
