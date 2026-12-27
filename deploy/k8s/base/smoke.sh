#!/usr/bin/env bash
# puppy-postgres smoke: schema dart ready.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
NS=loom

echo "== apply =="
kubectl apply -k "$ROOT"

echo "== wait pods =="
kubectl -n "$NS" rollout status deploy/puppy-postgres --timeout=180s

echo "== schema dart =="
kubectl -n "$NS" exec deploy/puppy-postgres -- \
  psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c 'CREATE SCHEMA IF NOT EXISTS dart;'
kubectl -n "$NS" exec deploy/puppy-postgres -- \
  psql -U postgres -d postgres -c '\dn dart'
echo "puppy-postgres smoke OK"
