# data/

원천에서 받은 샘플·캐시. git에는 이 README만 두고, 실제 dump는 로컬에 둔다.  
테넌트 원천 계획은 `tenants/<id>/sources.yaml`, 테스트용 최소 fixture는 `pipeline/tests/fixtures/<source>/`.  
dart Hydra 계획·설계: `tenants/dart/PLAN.md` · `tenants/dart/DESIGN.md`.  
dart-puppy 정형 PG 계획·설계: `tenants/dart-puppy/PLAN.md` · `tenants/dart-puppy/DESIGN.md`.

## 레이아웃

```
data/<source>/
  raw/            # API 원본 (JSON/XML/ZIP)
  ingest.jsonl    # Pipeline ingest 입력 (한 줄 = source_id, text, fields)
```

원천이 늘면 `<source>`만 추가한다. 예: `data/opendart/`.

## git

커밋: `data/README.md`, `tenants/<id>/sources.yaml`, `pipeline/tests/fixtures/<source>/`  
로컬만: `data/<source>/`, `.env`

## Open DART 샘플

인증키는 [Open DART](https://opendart.fss.or.kr/)에서 발급하고 `.env`에 둔다. 저장소에 키를 넣지 않는다.

```bash
# .env
DART_CRTFC_KEY=...   # 40자리
```

범위는 `tenants/dart/sources.yaml` (`corp_codes`, `bsns_year`, `reprt_code`).  
기업마스터(`corpCode.xml` → `dart.corp_master`) 계획: `tenants/dart-puppy/docs/corp-master.md`.  
`corp_code`·`stock_code`는 문자열로 다루고 앞자리 0을 유지한다.

```bash
set -a && source .env && set +a
mkdir -p data/opendart/raw/company data/opendart/raw/exctv_sttus

# 기업개황
curl -sS -G "https://opendart.fss.or.kr/api/company.json" \
  --data-urlencode "crtfc_key=${DART_CRTFC_KEY}" \
  --data-urlencode "corp_code=00126380" \
  -o data/opendart/raw/company/00126380.json

# 임원 현황 (사업보고서)
curl -sS -G "https://opendart.fss.or.kr/api/exctvSttus.json" \
  --data-urlencode "crtfc_key=${DART_CRTFC_KEY}" \
  --data-urlencode "corp_code=00126380" \
  --data-urlencode "bsns_year=2025" \
  --data-urlencode "reprt_code=11011" \
  -o data/opendart/raw/exctv_sttus/00126380_2025_11011.json
```

`ingest.jsonl` 한 줄 형태 (fixture와 동일):

```json
{"source_id": "opendart:company:00126380", "text": "…", "fields": {"type": "Organization", "ext_id": "00126380", "name": "…"}}
```

- `Organization.ext_id` = `corp_code` (8자리 문자열)
- `Person.ext_id` = `{corp_code}:{nm}:{birth_ym}`
- `WORKS_AT`: Person → Organization

테스트 fixture는 실제 공시 덤프가 아니라 합성 값(`00100000` / 예시전자 / 홍길동)이다.  
공식 가이드: [기업개황](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019002), [임원 현황](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS002&apiId=2019010).

## Pipeline / Argo

Hydra Stage1은 `fetch-source`가 먼저 `sources.yaml`을 읽어 `ingest.jsonl`을 만든다. 로컬:

```bash
.venv/bin/python -m pipeline.fetch_source --tenant-id dart --out-dir data/opendart
```

클러스터에서는 같은 모듈이 PVC `/work`에 쓰고, 키는 Secret `loom-opendart`의 `crtfc_key`다.

```bash
kubectl -n loom create secret generic loom-opendart --from-literal=crtfc_key="$DART_CRTFC_KEY"
```

Open DART는 실패도 HTTP 200인 경우가 있어 본문 `status`를 본다. `013`은 빈 결과, `020`(호출 한도)은 실패로 둔다. Puppy 워크플로에는 이 수집 스텝이 없다.

