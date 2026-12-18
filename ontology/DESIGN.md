# ontology — DESIGN

온톨로지 YAML **스키마 규칙**(컴포넌트 내부). 테넌트별 정본 파일은 `tenants/<tenant_id>/ontology.yaml`. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md).

## 역할

이 폴더는 **스키마·검증 규칙**만 둔다. 논리 타입의 **단일 정본(SSOT)** 은 각 테넌트의 `ontology.yaml`이다. 런타임·스토어 원천 매핑·`hosts`는 갖지 않는다.

## 디렉터리

```
ontology/
  DESIGN.md                     # 이 파일 — YAML 스키마 규칙
  examples/
    minimal.yaml                # 스키마 예시 미러(정본 아님)
tenants/<tenant_id>/
  ontology.yaml                 # 테넌트 Canonical SSOT (ontology_version 정본)
  stores/<store_id>/catalog.yaml
skills/
  ontology-authoring/           # 예약 — 미설계
  tenant-provisioning/          # 예약 — 미설계
```

루트 `ontology/pilot.yaml`은 **정본이 아니다**(M5에서 제거·이전). 파일럿 내용은 [tenants/dart/ontology.yaml](../tenants/dart/ontology.yaml) · [tenants/demo/ontology.yaml](../tenants/demo/ontology.yaml).

### 향후 skill — 미설계

| Skill | 역할 |
|-------|------|
| `skills/ontology-authoring/` | 테넌트 `ontology.yaml` 작성·검증·제안 |
| `skills/tenant-provisioning/` | store catalog·매핑·백엔드 배치 |

예약 제약:

- 온톨로지 skill: 정본은 `tenants/<id>/ontology.yaml`. HydraDB·DB·UI를 정본으로 삼지 않는다. `backend` / `source_mapping` / `hosts` 금지.
- 테넌트 provisioning skill: 논리 타입 정의 금지 — Canonical은 테넌트 `ontology.yaml`.
- 빈 SKILL stub 금지. 착수 시 `SKILL.md`와 함께.

## YAML 스키마 (논리만)

### 루트

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `ontology_version` | string (semver) | yes | **테넌트 SSOT.** store catalog·MCP/Pipeline 핀과 문자열 완전 일치 |
| `entities` | list | yes | 엔티티 타입 정의 |
| `relationships` | list | yes | 관계 타입 정의 |

### entity

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | yes | 테넌트 온톨로지 내 유일 타입 id (그래프 라벨) |
| `id_keys` | string[] | yes | 정규화·MERGE·**교차 스토어 조인** 키(순서 고정; **단일·복합 모두 허용**) |
| `properties` | list | yes | 속성 정의 |
| `properties[].name` | string | yes | |
| `properties[].type` | `string` \| `int` \| `float` \| `bool` | yes | `date`/`datetime`/`string[]`는 ROADMAP Defer |
| `properties[].required` | bool | no | 기본 false. `id_keys` 멤버는 사실상 required |
| `extract_hints` | object | no | Stage1 추출기 힌트 |
| `search_hints` | object | no | Stage2 검색 힌트 |

**넣지 않음:** `backend`, `source_mapping`, `hosts` — [store catalog](../tenants/demo/stores/hydra/catalog.yaml).

### relationship

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | yes | 테넌트 온톨로지 내 유일 관계 타입 |
| `from` / `to` | string | yes | 선언된 entity `name` |
| `properties` | list | no | entity.properties와 동일 형태 |
| `extract_hints` / `search_hints` | object | no | |

### 불변 규칙

- `id_keys` ⊆ `properties[].name`.
- `relationships[].from` / `to` ∈ `entities[].name`.
- Canonical에 스토어·DB 특화 필드를 두지 않는다.

### 교차 조인 · `id_keys` (M8 엔진 계약 초안)

1. 교차 스토어 조인 매칭은 **온톨로지 속성명 기준 `id_keys` 튜플 동등**이다. 내부 그래프 element id로 조인하지 않는다.
2. 스토어 물리 컬럼명이 다르면 store `mappings`가 **온톨로지 속성명으로 정규화**한다(Puppy `fields`의 논리 키 = 온톨로지명; Hydra는 속성명=온톨로지명).
3. 복합 `id_keys`는 순서까지 포함해 튜플로 비교한다.

### 중복 `hosts` (플래너 기본 정책)

동일 entity/relationship이 둘 이상 스토어 `hosts`에 있으면 **해당 스토어들을 모두 조회한 뒤 `id_keys`로 병합·중복 제거**. `hosts.priority` 등은 Defer. 상세: [mcp/DESIGN.md](../mcp/DESIGN.md).

## 버전

- `ontology_version` SSOT = 이 테넌트 YAML.
- store catalog 핀 ≠ SSOT → compiler 실패 · MCP 기동 거부 ([ARCHITECTURE.md](../ARCHITECTURE.md) §7).
- 변경: 테넌트 YAML PR → 전 스토어 catalog 핀 갱신 → compiler → Pipeline/MCP 재배포.

## `pending_review`와의 관계

ontology는 저장소를 갖지 않는다.  
`unknown_type` / `unknown_relationship` 승인 시에만 이 YAML을 확장·bump한다.  
`validation_failure`는 온톨로지 수정이 아니라 추출/보정 경로다 — [pipeline/DESIGN.md](../pipeline/DESIGN.md).

## 향후 확장 (Defer): `entity.actions`

에이전트가 엔티티 맥락에서 도메인 API를 호출할 때 `entities[]` 아래에 논리 액션만 선언한다. URL·`secret_ref`는 store/테넌트 바인딩으로 분리.

## 파일럿 최소 세트 (확정)

| 종류 | name | 비고 |
|------|------|------|
| entity | `Person` | `id_keys=[ext_id]`; `ext_id`·`name` (`string`) |
| entity | `Organization` | 동일 |
| relationship | `WORKS_AT` | `from=Person` → `to=Organization`; 속성 없음 |

정본 예: [../tenants/dart/ontology.yaml](../tenants/dart/ontology.yaml), [../tenants/demo/ontology.yaml](../tenants/demo/ontology.yaml).  
스키마 미러: [examples/minimal.yaml](examples/minimal.yaml).

## Commands

```bash
python3 ontology/check_pilot_alignment.py   # 테넌트 ontology · examples/minimal · ARCHITECTURE §3 정합
```
