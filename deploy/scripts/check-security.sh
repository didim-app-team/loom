#!/usr/bin/env bash
# M0a security gate: local-only cloud provider + documented smoke token.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BASE="$ROOT/deploy/k8s/base"
fail=0

say() { echo "$*"; }
bad() { echo "FAIL: $*" >&2; fail=1; }

say "== CLOUD_PROVIDER must be local =="
# Only env value lines — ignore comments / key names.
vals=$(grep -R --include='*.yaml' -nE 'CLOUD_PROVIDER' -A1 "$BASE" \
  | grep -E 'value:' || true)
if [[ -z "$vals" ]]; then
  bad "no CLOUD_PROVIDER value found in $BASE"
elif echo "$vals" | grep -vE 'value:[[:space:]]*local[[:space:]]*$'; then
  bad "CLOUD_PROVIDER is not local-only in $BASE"
else
  say "OK: CLOUD_PROVIDER=local"
fi

say "== smoke auth token must stay local-dev documented =="
SECRET="$BASE/hydradb-secret.yaml"
if [[ ! -f "$SECRET" ]]; then
  bad "missing $SECRET"
else
  if ! grep -qE 'Local OrbStack smoke only|local-development' "$SECRET"; then
    bad "hydradb-secret.yaml missing local-dev documentation marker"
  else
    say "OK: local-dev secret documented"
  fi
  if grep -qiE 'production|prod-token|live-secret' "$SECRET"; then
    bad "hydradb-secret.yaml looks production-bound"
  fi
fi

say "== no workflow_dispatch CD in .factory (host driver only for lab) =="
CD="$ROOT/.factory/cd.yaml"
if [[ -f "$CD" ]] && grep -qE '^[[:space:]]*workflow:' "$CD"; then
  bad ".factory/cd.yaml sets workflow: (lab cluster is host driver only)"
else
  say "OK: no workflow: in cd.yaml"
fi

if [[ "$fail" -ne 0 ]]; then
  echo "check-security: FAIL" >&2
  exit 1
fi
echo "check-security: PASS"
