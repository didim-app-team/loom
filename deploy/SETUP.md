# deploy — 로컬/클러스터 런북

## 대상

- 클러스터: **OrbStack** (`kubectl` context `orbstack`)
- 베이스: [k8s/base](k8s/base) — `puppy-postgres`만
- DART 정본: `loom` NS `puppy-postgres` schema `dart`

## 전제

```bash
kubectl config use-context orbstack
```

## 적용 · 스모크

```bash
kubectl apply -k deploy/k8s/base
bash deploy/k8s/base/smoke.sh
```

스모크: `puppy-postgres` Ready, schema `dart` 존재.

## 포트

| 서비스 | DNS | 포트 |
|--------|-----|------|
| DART PG | `puppy-postgres.loom.svc` | 5432 |

호스트: `kubectl -n loom port-forward svc/puppy-postgres 5432:5432`

## 정리

```bash
kubectl delete -k deploy/k8s/base
```

## Argo Workflows (Stage1)

```bash
bash deploy/k8s/argo/install-controller.sh
kubectl apply -k deploy/k8s/argo
```

- CronWorkflow → `loom-puppy-stage1` (corp-master → fnltt-bulk → stake-filings → corp-profile → filings → documents → parse-filings)
- `puppy-postgres` PVC `puppy-postgres-data` (40Gi)
- 관측: `kubectl -n loom get wf,cwf,wftmpl`

이미지가 없던 동안 고착된 Workflow는 지운다: `kubectl -n loom delete wf -l workflows.argoproj.io/cron-workflow`.
