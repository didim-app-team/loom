#!/usr/bin/env bash
# M0a host CD: kubectl apply -k + Hydra/Puppy smoke.
# Usage: bash deploy/scripts/apply-host.sh [<git-sha|tag>]
# Optional tag is ignored (no image pin yet); kept so tenant-cd host dispatch can pass one.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
NS=loom
TAG="${1:-}"

need() { command -v "$1" >/dev/null 2>&1 || { echo "need $1" >&2; exit 1; }; }
need kubectl

if [[ -n "$TAG" ]]; then
  echo "note: image tag '${TAG}' ignored for M0a kustomize apply (no pin yet)"
fi

if ! kubectl get ns aura >/dev/null 2>&1; then
  echo "blocked: namespace aura missing (Hydra ER PG prerequisite)" >&2
  exit 1
fi

echo "== host apply (ns=${NS}) =="
bash "$ROOT/deploy/k8s/base/smoke.sh"

echo "apply-host: PASS${TAG:+ (${TAG})}"
