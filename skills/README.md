# skills/

에이전트 skill 정본. Cursor는 `.cursor/skills` → 이 디렉터리 심볼릭 링크로 읽는다.

| 예약 경로 | 용도 | 상태 |
|-----------|------|------|
| `ontology-authoring/` | 논리 Canonical YAML 작성·검증·제안 | 미설계 · 코드/SKILL 없음 |
| `tenant-provisioning/` | 테넌트 catalog·매핑·백엔드 배치 | 미설계 · 코드/SKILL 없음 |

제약: 온톨로지 skill은 `backend`/`source_mapping`을 쓰지 않는다. 테넌트 skill은 논리 타입 정의를 쓰지 않는다. 빈 SKILL stub을 만들지 말고, 착수 시 `SKILL.md`와 함께 둔다.

정본 YAML: `ontology/` · `tenants/<id>/`. 결정적 산출물은 `compiler/`.
