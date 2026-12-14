# mcp — DESIGN

Stage2 에이전트 사용 **내부** 설계. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §6.

## 역할

가드된 MCP 도구만 노출하고, 인스턴스에 고정된 **단일 백엔드**(Hydra 또는 Puppy)로 조회한다.

## 배포 모델

**인스턴스 1 = `tenant_id` 1 + `ontology_version` 1 + `backend` 1.**  
기동 시 `mcp_tool_descriptors` 하나를 로드한다. 버전 맵·멀티 테넌트 공용 프로세스는 초기 범위 밖.

## 구성

| 부분 | 설명 |
|------|------|
| Tool registry | 단일 descriptors 로드 |
| Guard | type/predicate ⊆ 허용 목록; filters는 `eq`만 |
| Backend client | descriptors.`backend`에 따라 Hydra **또는** Puppy 하나만 |
| Tenant scope | Hydra 조회·패턴에 `tenant_id` 조건 필수 |

## 도구

### `list_entity_types` / `list_relationship_types`

허용 목록 + `ontology_version` / `backend` 반환.

### `search_entities`

1. `type` 허용 검사
2. `filters`: 키 ∈ 해당 타입 properties, 연산자는 **exact equality만**
3. 고정 백엔드로 조회 (Hydra면 `tenant_id` 필터)

### `get_neighbors` / `traverse` / `get_subgraph`

1. 관계 타입 허용 검사, limit·max_depth 상한
2. 동일 단일 백엔드만 사용 (교차 엔진 없음)

## 가드 실패

```json
{
  "error": "ontology_guard_rejected",
  "ontology_version": "0.1.0",
  "tenant_id": "demo",
  "message": "relationship type not allowed",
  "allowed_entity_types": ["Person", "Organization"],
  "allowed_relationship_types": ["WORKS_AT"]
}
```

## 명시적 비범위

- raw Cypher
- `backend: both` / 교차 다홉
- 한 프로세스에서 다중 ontology_version 서빙
- 온톨로지 수정·Pipeline 트리거
- filters의 부분 일치·범위 연산 (후속)

## Commands

(코드 없음 — 구현 마일스톤에서 추가)
