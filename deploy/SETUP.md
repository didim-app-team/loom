# deploy — 컨테이너 이미지

`deploy/Dockerfile`은 백엔드, SPA 빌드, `skills/`를 이미지 하나로 묶는다. 빌드 context는 저장소 루트다.

## 로컬 실행

```bash
docker build -f deploy/Dockerfile -t loom .
docker run --rm -p 8080:8080 -v loom-data:/data -e LOOM_SECRET_KEY=<64자리 hex> loom
```

- 포트: `8080` (`LOOM_LISTEN=0.0.0.0:8080`)
- 메타데이터: `/data/loom.db` (`LOOM_METADATA_URL=sqlite:/data/loom.db`). 실행 사용자는 uid `10001`이다
- `/mcp`는 `Host`가 `localhost`·`127.0.0.1`·`::1`인 요청만 받는다

## CI 이미지

`.github/workflows/ci.yml`이 `main` push에서 테스트를 통과하면 `ghcr.io/didim-app-team/loom`에 linux/amd64·linux/arm64 멀티 아키텍처 이미지를 올린다. 태그는 `latest`와 `sha-<커밋 7자리>`다.
