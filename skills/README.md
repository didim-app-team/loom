# skills/

에이전트 skill 정본. Cursor는 `.cursor/skills` → 이 디렉터리 심볼릭 링크로 읽는다.

| 예약 경로 | 용도 | 상태 |
|-----------|------|------|
| `ontology-authoring/` | 테넌트 `ontology.yaml`(`tenants/<id>/ontology.yaml` SSOT) 작성·검증·제안 | 미설계 · 코드/SKILL 없음 |
| `tenant-provisioning/` | store catalog·매핑·백엔드 배치 (`tenants/<id>/stores/<store_id>/`) | 미설계 · 코드/SKILL 없음 |

제약: 온톨로지 skill은 `backend`/`source_mapping`/`hosts`를 쓰지 않는다. 테넌트 skill은 논리 타입 정의를 쓰지 않는다. 빈 SKILL stub을 만들지 말고, 착수 시 `SKILL.md`와 함께 둔다.

정본 YAML: `tenants/<id>/ontology.yaml` · `tenants/<id>/stores/`. 스키마 규칙: [tenants/DESIGN.md](../tenants/DESIGN.md). 결정적 산출물은 `compiler/`.
