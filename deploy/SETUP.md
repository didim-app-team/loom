# deploy — 로컬/클러스터 런북

## 대상

- 클러스터: **OrbStack** (`kubectl` context `orbstack`)
- M0a 베이스: [k8s/base](k8s/base) (Kustomize)
- Hydra 보조 PG: **`aura` NS** `aura-pg` 우선 (스키마 `loom`만; 앱 스키마와 분리). 없으면 `pipeline.pg_target`이 aura 동 major CNPG(`loom` NS `loom-pg`) 설치 플랜을 냄
- Puppy 원천 PG: `loom` NS `puppy-postgres` (modern 시드 + schema `dart` — Hydra 인덱스 PG와 별개)

## 전제

```bash
kubectl config use-context orbstack
kubectl get ns aura   # aura-pg 존재
```

## 적용 · 스모크

```bash
kubectl apply -k deploy/k8s/base
bash deploy/k8s/base/smoke.sh
```

스모크가 하는 일:

1. HydraDB / PuppyGraph / puppy-postgres Ready
2. `aura` DB에 `CREATE SCHEMA loom`
3. Hydra OpenCypher `MERGE` + `MATCH` 1회
4. Puppy `POST /schema` (modern JSON) 1회

## 포트 (클러스터 내부)

| 서비스 | DNS | 포트 |
|--------|-----|------|
| Hydra Bolt / HTTP / admin | `hydradb.loom.svc` | 7687 / 8443 / 9090 |
| Puppy UI / Bolt | `puppygraph.loom.svc` | 8081 / 7687 |
| Puppy seed PG | `puppy-postgres.loom.svc` | 5432 |
| aura pooler | `aura-pg-pooler.aura.svc` | 5432 |

호스트에서 보려면 `kubectl -n loom port-forward svc/hydradb 8443:8443` 등.

## `loom.*` 테이블 (aura DB)

pgvector는 `public` 스키마에(슈퍼유저), 테이블은 스키마 소유자 `aura`로 만든다. 두 번 실행해도 안전(`IF NOT EXISTS`). 예전에 `loom`에 설치했다면 `ALTER EXTENSION vector SET SCHEMA public`으로 옮긴다(기존 열은 그대로 따라감).

```bash
kubectl -n aura exec aura-pg-1 -c postgres -- psql -U postgres -d aura -c 'CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public'
{ echo 'SET ROLE aura;'; .venv/bin/python -m pipeline.loom_pg ddl; } | kubectl -n aura exec -i aura-pg-1 -c postgres -- psql -U postgres -d aura -v ON_ERROR_STOP=1
```

호스트에서 ER 보류 쓰기(`hydra_load --loom-dsn`): `kubectl -n aura port-forward svc/aura-pg-rw 5433:5432` 후 `LOOM_PG_DSN`에 `aura-pg-app` 시크릿의 접속 정보(호스트만 `localhost:5433`)를 넣는다.

## 정리

```bash
kubectl delete -k deploy/k8s/base
# loom 스키마는 aura에 남음 — 필요 시: DROP SCHEMA loom CASCADE;
```

## Argo Workflows (Stage1 오케스트레이션)

M2: controller만 설치하고 **Server/UI는 끈다**. Workflow는 `loom` NS.

```bash
bash deploy/k8s/argo/install-controller.sh
# values: deploy/k8s/argo/values-controller.yaml (server.enabled=false)
# templates/cron: kubectl apply -k deploy/k8s/argo  (스크립트가 포함)
```

- Hydra CronWorkflow → `loom-hydra-stage1` (fetch-source → pre-er → embed-index → er-classify → active-merge, `ontology_version: 0.4.1`)
- Puppy CronWorkflow → `loom-puppy-stage1` (corp-master → fnltt-bulk → stake-filings → corp-profile 직렬 → graph-views → load-source → deploy-schema, `ontology_version: 0.4.1`)
- Puppy 원천 영속성: `puppy-postgres`는 `puppy-postgres-data` PVC(40Gi, `PGDATA=/var/lib/postgresql/data/pgdata`)를 사용한다. 기존 `emptyDir` 기동 파드를 교체할 때는 먼저 `pg_dump` 백업 후 적용한다.
- 내구성: 스텝 `retryStrategy` + 파라미터 `run_id` (idempotent MERGE)
- UI 없음 — `kubectl -n loom get wf,cwf,wftmpl` / `argo` CLI

계약·빌더: `pipeline.argo` ([pipeline/DESIGN.md](../pipeline/DESIGN.md)).

스텝 이미지 `ghcr.io/didim-app-team/loom-pipeline:main`은 `main` push 시 GitHub Actions(`.github/workflows/pipeline-image.yml`)가 빌드·푸시한다. 패키지가 없거나 private이면 kubelet이 익명 토큰 `403`으로 `ImagePullBackOff`. 첫 푸시 후 GHCR 패키지를 **public**으로 두거나, private이면 pull secret을 SA에 붙인다:

```bash
kubectl -n loom create secret docker-registry ghcr-pull \
  --docker-server=ghcr.io --docker-username=<user> --docker-password=<PAT read:packages>
kubectl -n loom patch sa loom-pipeline -p '{"imagePullSecrets":[{"name":"ghcr-pull"}]}'
```

이미지가 없던 동안 고착된 Workflow는 지워야 Cron이 다시 돈다: `kubectl -n loom delete wf -l workflows.argoproj.io/cron-workflow`.

## 비고

- Hydra는 M0a에서 **`CLOUD_PROVIDER=local`** 단일 노드(PVC). 프로덕션 Helm(S3/TLS)은 이후.
- HydraDB 이미지는 `0.6.0`으로 고정(`latest` 금지). 0.5.x 스토어는 호환되지 않아 업그레이드 시 `hydradb-store` PVC를 새로 만든다. 적재 Cypher 제약은 ARCHITECTURE §4 「Hydra 물리 식별」.
- `hydradb-auth` 토큰은 로컬 스모크용 고정값 — 공유 환경에서 교체. 마운트 경로는 `/etc/hydradb`( `/run/secrets` 는 SA 토큰과 충돌).
- OrbStack에서 검증 완료: Hydra `MERGE`/`MATCH`, Puppy schema upload, `aura`에 `loom` 스키마.
