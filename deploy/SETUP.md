# deploy — 컨테이너와 OrbStack

`deploy/Dockerfile`은 백엔드, SPA 빌드, `skills/`를 이미지 하나로 묶는다. 빌드 context는 저장소 루트다. 클러스터 배포는 [k8s/base](k8s/base)다.

## 로컬 실행

```bash
docker build -f deploy/Dockerfile -t loom .
docker run --rm -p 8080:8080 -v loom-data:/data -e LOOM_SECRET_KEY=<64자리 hex> loom
```

- 포트: `8080` (`LOOM_LISTEN=0.0.0.0:8080`)
- 메타데이터: `/data/loom.db` (`LOOM_METADATA_URL=sqlite:/data/loom.db`). 실행 사용자는 uid `10001`이다
- `/mcp`는 기본으로 `Host`가 `localhost`·`127.0.0.1`·`::1`인 요청만 받는다. 다른 호스트는 `LOOM_MCP_ALLOWED_HOSTS`에 쉼표로 넣는다

## CI 이미지

`.github/workflows/ci.yml`이 `main` push에서 테스트를 통과하면 `ghcr.io/didim-app-team/loom`에 linux/amd64·linux/arm64 멀티 아키텍처 이미지를 올린다. 태그는 `latest`와 `sha-<커밋 7자리>`다.

## OrbStack

대상은 context `orbstack`, 네임스페이스 `loom`이다. 기존 `puppy-postgres`는 그대로 둔다.

```bash
kubectl config use-context orbstack
kubectl -n loom get secret loom >/dev/null 2>&1 || kubectl -n loom create secret generic loom --from-literal=LOOM_SECRET_KEY="$(openssl rand -hex 32)"
kubectl apply -k deploy/k8s/base
kubectl -n loom rollout status deploy/loom
```

- UI·API·MCP: `http://loom.loom.svc.cluster.local:8080`
- 메타데이터 PVC: `loom-data`
- 비밀: Secret `loom`의 `LOOM_SECRET_KEY`. 저장소에 두지 않는다

로컬에서 고친 이미지를 쓰려면 태그를 `latest`가 아닌 값으로 빌드하고 Deployment 이미지를 그 태그로 바꾼다. OrbStack은 `:latest`를 항상 다시 pull한다.

```bash
docker build -f deploy/Dockerfile -t loom:dev .
kubectl -n loom set image deploy/loom loom=loom:dev
```

## 정리

```bash
kubectl -n loom delete deploy/loom svc/loom pvc/loom-data
```
