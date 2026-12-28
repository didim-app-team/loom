#!/usr/bin/env bash
# HydraDB 통합 테스트용 단일 노드를 띄운다.
set -euo pipefail
data="${TMPDIR:-/tmp}/loom-hydra-test"

case "${1:-}" in
up)
  mkdir -p "$data/store"
  printf '%s\n' 'local-development-token-32-bytes' > "$data/auth-token"
  chmod 600 "$data/auth-token"
  docker run -d --name loom-hydra-test \
    -p 127.0.0.1:17691:7687 -p 127.0.0.1:19090:9090 \
    -v "$data/store:/data" \
    -v "$data/auth-token:/run/secrets/auth-token:ro" \
    -e CLOUD_PROVIDER=local -e LOCAL_PATH=/data \
    -e GRAPH_NAMESPACE=default -e GRAPH_ID=default \
    -e GRAPH_CELL_ID=cell-0 -e GRAPH_CELLS=cell-0 -e GRAPH_NODE_ID=node-0 \
    -e GRAPH_ADVERTISED_BOLT_ADDR=127.0.0.1:17691 \
    -e GRAPH_BOLT_NODE_ADDRESSES=node-0=127.0.0.1:17691 \
    -e GRAPH_AUTH_TOKEN_FILE=/run/secrets/auth-token -e GRAPH_ALLOW_PLAINTEXT=true \
    ghcr.io/hydra-db/hydradb:0.6.0 >/dev/null
  until curl -fsS -o /dev/null http://127.0.0.1:19090/readyz 2>/dev/null; do sleep 1; done
  echo "hydradb ready on bolt://127.0.0.1:17691"
  ;;
down)
  docker rm -f loom-hydra-test >/dev/null
  rm -rf "$data"
  ;;
*)
  echo "usage: $0 up|down" >&2
  exit 2
  ;;
esac
