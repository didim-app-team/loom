#!/usr/bin/env bash
# PuppyGraph 통합 테스트용 Postgres와 PuppyGraph를 띄운다.
set -euo pipefail
dir="$(cd "$(dirname "$0")" && pwd)"

case "${1:-}" in
up)
  docker network create loom-puppy >/dev/null
  docker run -d --name loom-puppy-pg --network loom-puppy -e POSTGRES_PASSWORD=postgres123 postgres:16-alpine >/dev/null
  docker run -d --name loom-puppy-test --network loom-puppy \
    -p 127.0.0.1:17690:7687 -p 127.0.0.1:18091:8081 \
    -e PUPPYGRAPH_USERNAME=puppygraph -e PUPPYGRAPH_PASSWORD=puppygraph123 \
    -e BOLTSERVER_AUTHENTICATION_ENABLED=true \
    puppygraph/puppygraph:latest >/dev/null
  until docker exec loom-puppy-pg pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; do sleep 1; done
  docker exec -i loom-puppy-pg psql -q -U postgres -v ON_ERROR_STOP=1 <<'SQL'
CREATE SCHEMA loom;
CREATE TABLE loom.employee (emp_id text primary key, full_name text, age int, born date, seen timestamptz, hidden text);
INSERT INTO loom.employee VALUES ('p1','Ada',36,'1815-12-10','2024-01-02T03:04:05Z','x'),('p2','Grace',45,null,null,null),('p3','Linus',9,null,null,null);
CREATE TABLE loom.company (cid text primary key, title text);
INSERT INTO loom.company VALUES ('o1','Acme');
CREATE TABLE loom.employed (id text, f text, t text, from_year int);
INSERT INTO loom.employed VALUES ('e1','p1','o1',1843);
CREATE TABLE loom.friend (id text, f text, t text);
INSERT INTO loom.friend VALUES ('k1','p1','p2'),('k2','p2','p3');
SQL
  until curl -s -o /dev/null http://127.0.0.1:18091; do sleep 2; done
  curl -sf -u puppygraph:puppygraph123 -H 'content-type: application/json' \
    -d @"$dir/puppygraph-schema.json" http://127.0.0.1:18091/schema | grep -q '"ok":true'
  echo "puppygraph ready on bolt://127.0.0.1:17690"
  ;;
down)
  docker rm -f loom-puppy-test loom-puppy-pg >/dev/null
  docker network rm loom-puppy >/dev/null
  ;;
*)
  echo "usage: $0 up|down" >&2
  exit 2
  ;;
esac
