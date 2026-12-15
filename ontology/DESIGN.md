# ontology — DESIGN

Canonical Ontology **내부** 설계. 컴포넌트 간 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md).

## 역할

git에 둔 YAML이 **논리** 추출·검색 허용 집합의 단일 정본이다. 런타임·테넌트 원천 매핑을 갖지 않는다.

## 디렉터리

```
ontology/
  DESIGN.md
  pilot.yaml                # 파일럿 Canonical 정본 (M0)
  examples/
    minimal.yaml            # pilot.yaml 미러(문서·예시용)
tenants/
  demo/
    catalog.yaml            # backend · sources · mappings (정본 아님)
skills/                       # 에이전트 skill 정본 (아래)
  ontology-authoring/       # 예약 — 미설계
  tenant-provisioning/      # 예약 — 미설계
.cursor/skills -> ../skills   # Cursor용 심볼릭 링크
```

### 향후 skill — 미설계

코드 패키지 대신 **에이전트 skill**로 둔다. 정본 경로: [`skills/`](../skills/README.md). Cursor는 `.cursor/skills` → `skills/` 링크.

| Skill | 역할 |
|-------|------|
| `skills/ontology-authoring/` | 논리 Canonical YAML 작성·검증·제안 |
| `skills/tenant-provisioning/` | catalog·매핑·백엔드 배치 |

예약 제약(설계 전에도 불변):

- 온톨로지 skill: 정본은 git YAML. HydraDB·DB·UI를 정본으로 삼지 않는다 ([ARCHITECTURE.md](../ARCHITECTURE.md) §1.2). `backend` / `source_mapping` 금지.
- 테넌트 skill: 논리 타입 정의 금지 — Canonical은 `ontology/`.
- 빈 SKILL stub 금지. 착수 시 `SKILL.md`와 함께.
- 결정적 변환·CI 검증이 필요해지면 `compiler/`/CI로 승격 (skill과 역할 분리).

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
| `properties[].type` | `string` \| `int` \| `float` \| `bool` | yes | `date`/`datetime`/`string[]`는 ROADMAP Defer — Canonical에 필요 시 ontology·compiler 동시 확장 |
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

## 향후 확장 (Defer): `entity.actions`

M0~M4 범위 밖. 에이전트가 엔티티 맥락에서 도메인 API를 호출해야 할 때 `entities[]` 아래에 논리 액션만 선언한다.

```yaml
# entities[].actions[] (예정 스케치)
actions:
  - name: create_ticket
    description: "해당 조직에 지원 티켓 생성"
    requires_entity_key: true   # true면 id_keys 바인딩 필수
    risk_level: write           # read | write | destructive (예시)
    params:
      - name: title
        type: string
        required: true
```

- `actions[].name`은 동일 `entity` 내 유일.
- URL, HTTP 메서드, 헤더, `secret_ref`는 여기에 두지 않고 `tenants/<id>/catalog.yaml`로 분리한다.

## 파일럿 최소 세트 (확정)

합의 범위 ([ROADMAP.md](../ROADMAP.md) 결정 로그 2026-12-15). Canonical 정본: [pilot.yaml](pilot.yaml).

| 종류 | name | 비고 |
|------|------|------|
| entity | `Person` | `id_keys=[ext_id]`; `ext_id`·`name` (`string`) |
| entity | `Organization` | 동일 |
| relationship | `WORKS_AT` | `from=Person` → `to=Organization`; 속성 없음 |

범위 밖(이후 필요 시): 추가 타입(Document 등), `date`/`datetime`/`string[]`(ROADMAP Defer), 복합 `id_keys`.

## 샘플

- 파일럿 Canonical 정본: [pilot.yaml](pilot.yaml)
- 예시 미러: [examples/minimal.yaml](examples/minimal.yaml)
- 테넌트(Hydra 예): [../tenants/demo/catalog.yaml](../tenants/demo/catalog.yaml)

## Commands

```bash
python3 ontology/check_pilot_alignment.py   # ARCHITECTURE §3 · pilot.yaml · examples/minimal.yaml 정합
```
