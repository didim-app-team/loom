# ROADMAP.md

수행 계획. 계약은 [ARCHITECTURE.md](ARCHITECTURE.md).

## 현재

**설계 단계.** 구현 코드는 착수하지 않는다. 설계 산출물은 ARCHITECTURE / README / 각 DESIGN / 샘플 YAML.

## 구현 착수 조건

다음을 **모두** 확정한 뒤 M0로 간다.

1. ARCHITECTURE §1 계약 합의 (테넌트 단일 백엔드, mapping 테넌트 분리 포함)
2. 파일럿 최소 entities / relationships 세트
3. 파일럿 테넌트 `backend` (`hydra` \| `puppy`) 및 1순위 원천 DB(Puppy일 때, 예: PostgreSQL)
4. 격리 정책 확인: Hydra `tenant_id` + `:PendingReview` 라벨 (ARCHITECTURE §1.11)
5. Hydra ER/벡터 인덱스 정책 확인 (ARCHITECTURE §1.12–13): Postgres 파생 인덱스(aura NS 우선·스키마 `loom`), Active 수동 승격, Rejected=`loom` 테이블, 1홉 재임베딩

## 마일스톤

| ID | 내용 | 완료 기준 |
|----|------|-----------|
| **M0a** | 로컬 인프라 스모크 | HydraDB + PuppyGraph (+ 필요 시 Postgres) compose 기동; 샘플 Cypher/`schema` 배포 1회 성공 (방언·포맷 확인) |
| **M0** | 파일럿 Canonical YAML + demo catalog | compiler 입력 가능한 논리 온톨로지 + 테넌트 `backend`/mappings |
| **M1** | `compiler/` TDD | golden: extract/hydra 템플릿(복합 `id_keys`·`tenant_id`) / puppy_schema / mcp descriptors; `backend`별 산출물 분기 |
| **M2** | `pipeline/` | Hydra: 추출·ER 밴드·reason별 pending·Active MERGE·Postgres 인덱스 동기화; Puppy: schema 배포만 |
| **M3** | `mcp/` | 인스턴스 1:1 핀; exact filter; 단일 백엔드 조회·가드 |
| **M4** | 테넌트 E2E | 선택한 모드로 Pipeline→MCP 스모크 (compose는 M0a에서 이미 존재) |

순서: **M0a → M0 → M1 → M2∥M3 → M4**.

### M1 체크리스트

- 임의/`복합` `id_keys` 파라미터 바인딩 일반화
- `tenant_id`를 hydra 템플릿·descriptors에 반영
- 속성 타입: 파일럿에 `date` / `datetime` / `string[]` 필요 시 ontology 스키마·compiler 동시 확장

### M2 체크리스트 (Hydra)

- 노드 텍스트 + 1홉 관계 텍스트 임베딩 → Postgres 파생 인덱스
- ER: `id_keys` 우선, 중간 밴드 `identity_ambiguous`(Pending), 낮은 밴드 Rejected(`loom` 테이블)
- PG: aura NS 우선 · 없으면 aura 동버전 · 스키마 `loom`만 사용
- Active 승격은 수동; 확정분만 Hydra 일괄 `MERGE` 후 인덱스 동기화
- 이웃 1홉 변경 시 재임베딩; Puppy 경로에 ER/벡터 없음

## 이후

- `ontology/tools/` — 온톨로지 자동 생성·관리 (위치만 예약, **설계 미착수**; 정본은 YAML — [ontology/DESIGN.md](ontology/DESIGN.md))
- `backend: both` / 교차 다홉 (초기 제외분)
- filters 부분 일치·범위
- 추가 Puppy 커넥터
- ER Pending Active 승격·Rejected 검토 UI (스키마 `pending_review` 승인 UI 포함)
- Puppy 원천 옆 외부 벡터 시드(Stage1 밖, 필요 시)

## 결정됨 (설계)

- Hydra: 그래프 = Active 정본, Postgres = ER/검색 파생 인덱스(+ Rejected 보관)
- Active 승격 = 수동; Rejected = `loom` 스키마 내 별도 테이블; 임베딩 재계산 = 이웃 1홉
- ER·벡터 파이프라인 = Hydra-only (Puppy 네이티브 벡터 없음, Stage1 ER 없음)
- Stage1 K8s 오케스트레이션: **Argo Workflows** (controller + `CronWorkflow`/WorkflowTemplate). **Argo Server/UI는 두지 않음** (`server.enabled=false`); 제출·조회는 `kubectl` / `argo` CLI. 내구성은 스텝 재시도 + 앱 idempotent MERGE/`run_id`에 둠.
- Hydra 보조 PG: **`aura` NS 인스턴스 우선** → 없으면 aura와 동일 major/CNPG로 설치. 객체는 전부 **스키마 `loom`**.

## 미결정 (착수 전·직후)

- 파일럿 도메인 온톨로지 세트
- 파일럿 `backend` 우선순위
- 비정형 추출기(LLM vs 규칙) 1차 선택
- 속성 타입 확장 여부 (`date` / `datetime` / `string[]`)
- ER 유사도 임계값(중간/낮음 밴드) 수치
- 임베딩 모델·차원
- `ontology/tools/` 범위·형태 (CLI vs API/UI, 자동 생성 입력원) — 설계 전
