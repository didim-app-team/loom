#!/usr/bin/env bash
# Install Argo Workflows controller (Server/UI disabled) + loom WorkflowTemplate/CronWorkflow.
# Requires: helm, kubectl. Chart: argo/argo-workflows (pin via CHART_VERSION).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
ARGO_NS=argo
CHART_VERSION="${CHART_VERSION:-0.45.11}"
need() { command -v "$1" >/dev/null 2>&1 || { echo "need $1" >&2; exit 1; }; }
need helm
need kubectl

helm repo add argo https://argoproj.github.io/argo-helm 2>/dev/null || true
helm repo update argo
kubectl get ns "$ARGO_NS" >/dev/null 2>&1 || kubectl create ns "$ARGO_NS"
helm upgrade --install argo-workflows argo/argo-workflows \
  --namespace "$ARGO_NS" \
  --version "$CHART_VERSION" \
  -f "$ROOT/deploy/k8s/argo/values-controller.yaml" \
  --wait

kubectl apply -k "$ROOT/deploy/k8s/argo"
echo "argo-install: PASS (server/UI disabled; templates in loom NS)"
