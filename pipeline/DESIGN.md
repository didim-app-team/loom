# pipeline — DESIGN

Stage1 적재 **내부** 설계. 계약은 [ARCHITECTURE.md](../ARCHITECTURE.md) §5.

## 역할

테넌트 `backend`에 따라 Hydra 적재 또는 Puppy schema 배포를 수행한다. 에이전트 검색은 하지 않는다.

## 모드별 경로

### `backend: hydra`

```mermaid
flowchart TD
  In[Ingest]
  Ext[Extract]
  Norm[Normalize_Validate]
  Split{Classify}
  HydraLoad[Hydra_MERGE]
  Pending[PendingReview_write]
  In --> Ext --> Norm --> Split
  Split -->|ok| HydraLoad
  Split -->|unknown_or_validation| Pending
```

1. Ingest → Extract(`extract_schema` hints) → Normalize(`id_keys`, 타입)
2. Classify → 본그래프 또는 `pending_review`
3. Hydra `MERGE` (`tenant_id` + `id_keys`)

### `backend: puppy`

```mermaid
flowchart TD
  In2[Ingest_or_Trigger]
  Deploy[Puppy_schema_catalog_deploy]
  In2 --> Deploy
```

- 추출·Hydra 적재·`pending_review` **없음**
- `puppy_schema.json` + catalog secret 주입·배포만 (온톨로지/매핑 bump 또는 수동 트리거)

## `pending_review` (Hydra만)

| 필드 | 설명 |
|------|------|
| `fingerprint` | idempotent 키 |
| `reason` | `unknown_type` \| `unknown_relationship` \| `validation_failure` |
| `raw_type` / `payload` | 원본 후보 |
| `run_id`, `tenant_id`, `ontology_version`, `source_id`, `created_at` | 메타 |

재처리:
- `unknown_*` → Canonical YAML 확장 → 버전 bump → compiler → 재처리 잡
- `validation_failure` → `extract_hints` 보강 후 재추출, 또는 수동 보정 후 재투입

격리: `:PendingReview` + `tenant_id`. 폐기 없음.

## Hydra 적재

- 템플릿의 `tenant_id`·복합 `id_keys` 바인딩을 그대로 사용
- 관계 `MERGE`로 재실행 안전
- 배치 크기·타임아웃은 self-host 한도에 맞춤

## 관측

`run_id`, `tenant_id`, `ontology_version`, `backend`, 성공/pending(reason별)/실패 카운트.

## Commands

(코드 없음 — 구현 마일스톤에서 추가)
