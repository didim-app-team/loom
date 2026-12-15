#!/usr/bin/env bash
# M0a verify-only: rollout + hydradb admin /readyz (no apply).
set -euo pipefail

NS=loom
TIMEOUT="${TIMEOUT_SEC:-300}"

need() { command -v "$1" >/dev/null 2>&1 || { echo "need $1" >&2; exit 1; }; }
need kubectl
need curl

if ! kubectl get ns "$NS" >/dev/null 2>&1; then
  echo "blocked: namespace ${NS} missing — run apply-host / smoke first" >&2
  exit 1
fi

echo "== rollout =="
kubectl -n "$NS" rollout status deploy/hydradb --timeout="${TIMEOUT}s"
kubectl -n "$NS" rollout status deploy/puppy-postgres --timeout=180s
kubectl -n "$NS" rollout status deploy/puppygraph --timeout=420s

echo "== smoke http (admin /readyz) =="
URL="http://hydradb.${NS}.svc.cluster.local:9090/readyz"
code=$(curl -sS -o /tmp/loom-m0a-readyz.body -w "%{http_code}" \
  --connect-timeout 5 --max-time 20 "$URL" || echo "000")
if [[ "$code" == "000" ]]; then
  SVC_IP=$(kubectl -n "$NS" get svc hydradb -o jsonpath='{.spec.clusterIP}')
  URL="http://${SVC_IP}:9090/readyz"
  code=$(curl -sS -o /tmp/loom-m0a-readyz.body -w "%{http_code}" \
    --connect-timeout 5 --max-time 20 "$URL" || echo "000")
fi
echo "HTTP $code for $URL"
head -c 200 /tmp/loom-m0a-readyz.body || true
echo
test "$code" = "200"

echo "verify-m0a: PASS"
