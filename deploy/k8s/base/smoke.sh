#!/usr/bin/env bash
# M0a OrbStack smoke: Hydra MERGE/MATCH + Puppy schema + aura loom schema.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
NS=loom
TOKEN=local-development-token-32-bytes

echo "== apply =="
kubectl apply -k "$ROOT"

echo "== wait pods =="
kubectl -n "$NS" rollout status deploy/hydradb --timeout=300s
kubectl -n "$NS" rollout status deploy/puppy-postgres --timeout=180s
kubectl -n "$NS" rollout status deploy/puppygraph --timeout=420s

echo "== aura: CREATE SCHEMA loom =="
kubectl -n aura exec aura-pg-1 -c postgres -- \
  psql -U postgres -d aura -v ON_ERROR_STOP=1 -c 'CREATE SCHEMA IF NOT EXISTS loom AUTHORIZATION aura;'
kubectl -n aura exec aura-pg-1 -c postgres -- \
  psql -U postgres -d aura -c '\dn loom'

cleanup() {
  kubectl -n "$NS" delete pod/smoke-curl --ignore-not-found --wait=false >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== hydra sample MERGE + MATCH (in-cluster) =="
kubectl -n "$NS" delete pod/smoke-curl --ignore-not-found --wait=false >/dev/null 2>&1 || true
kubectl -n "$NS" run smoke-curl --restart=Never --image=curlimages/curl:8.14.1 --command -- sleep 600
kubectl -n "$NS" wait --for=condition=Ready pod/smoke-curl --timeout=120s

hydra_q() {
  local q="$1" body
  body="$(python3 -c 'import json,sys; print(json.dumps({"cell_id":"cell-0","query":sys.argv[1],"consistency":"strong"}))' "$q")"
  kubectl -n "$NS" exec -i smoke-curl -- curl -fsS \
    "http://hydradb.${NS}.svc.cluster.local:8443/v1/graphs/default/query" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "X-Graph-Namespace: default" \
    -H "Content-Type: application/json" \
    -d "$body"
}

hydra_q "MERGE (a:Person {id: 900001, name: 'loom-smoke'})-[:WORKS_AT]->(b:Organization {id: 900002, name: 'loom-org'})" >/dev/null
MATCH_OUT="$(hydra_q "MATCH (a:Person {id: 900001})-[:WORKS_AT]->(b:Organization) RETURN a.name AS person, b.name AS org")"
echo "$MATCH_OUT" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("rows"), d; print("hydra ok:", d["rows"])'

echo "== puppy schema upload =="
kubectl -n "$NS" get cm puppy-schema -o jsonpath='{.data.schema\.json}' > /tmp/loom-puppy-schema.json
kubectl -n "$NS" cp /tmp/loom-puppy-schema.json smoke-curl:/tmp/schema.json
kubectl -n "$NS" exec smoke-curl -- curl -fsS -X POST \
  -H "content-type: application/json" \
  --data-binary @/tmp/schema.json \
  -u "puppygraph:puppygraph123" \
  "http://puppygraph.${NS}.svc.cluster.local:8081/schema" | head -c 400
echo
echo "M0a K8s smoke OK"
