# dart / store hydra — DESIGN

테넌트 `dart` Hydra 스토어의 Open DART 배치. 계획: [PLAN.md](PLAN.md).  
컴포넌트 내부 구현은 [pipeline/DESIGN.md](../../../../pipeline/DESIGN.md). 계약은 [ARCHITECTURE.md](../../../../ARCHITECTURE.md).

## 배치

| 파일 | 역할 |
|------|------|
| `catalog.yaml` | `store_id: hydra`, `backend: hydra`, `ontology_version: "0.1.0"`, `hosts` |
| `sources.yaml` | Hydra 수집 계획. compiler는 읽지 않음 |
| `PLAN.md` | 범위·순서·검증 |
| `tenants/dart/ontology.yaml` | 테넌트 논리 정본 (SSOT; 이 폴더에 두지 않음) |

`catalog.yaml`의 `sources`는 Puppy용이라 hydra에서는 비워 둔다. `mappings`는 Puppy의 테이블 매핑 용도가 아니라 **문서 서식·의미 코드 → 속성 매핑**을 담는 자리다(결정 2026-12-18, [ROADMAP.md](../../../../ROADMAP.md)). `documents.<ACODE>.emit[]`로 채운다(모양: [ARCHITECTURE.md](../../../../ARCHITECTURE.md) §3). 현재 `12020`(E005)만 작성했다. 초안은 `skills/unstructured-ontology-extraction` 3단계 산출물.  
`tenants/demo/`는 단일 hydra store 스모크용.

저장소(Hydra/PG) 데이터 모델·PK에서 `tenant_id` 컬럼/속성은 폐기하고 `store_id`로만 격리한다. 카탈로그 YAML의 `tenant_id`는 소속 표기용 메타데이터이며 생략 가능(있으면 디렉터리 `tenants/<id>`와 일치).

## 원천

Open DART (`sources.yaml` `type: opendart`, `secret_ref: env:DART_CRTFC_KEY`).

| 구분 | API | ingest |
|------|-----|--------|
| 정형 | `company.json` | `fields.type=Organization`, `ext_id=corp_code`, `name=corp_name`. `corp_code` 건별. 전체 마스터는 [corpCode](../puppy/docs/corp-master.md) |
| 정형 | `exctvSttus.json` | `Person` + `OFFICER_OF`. `Person.ext_id={corp_code}:{nm}:{birth_ym}` |
| 목록 | `list.json` | 원문 대상 `rcept_no` 선정. 그 자체는 엔티티가 아님 |
| 비정형 | `document.xml` (ZIP) | 본문을 `text`에 넣고 `fields`는 회사 키 등 최소만 |

원문 ingest 한 줄 (계획):

- `source_id`: `opendart:document:{rcept_no}`
- `text`: ZIP에서 꺼낸 본문
- `fields`: `corp_code`, `rcept_no`, `report_nm`. Document 타입이 생기기 전에는 `fields.type`을 넣지 않음

`company` · `exctvSttus`에 더해 `sources.yaml`의 `documents` 블록이 있으면 `list.json`(전 페이지, `corp_cls`×`pblntf_detail_ty` 조합) → `document.xml` ZIP을 받아 원문 행을 만든다(`pipeline.opendart.documents`). 키: `bgn_de`·`end_de`(필수; corp_code 없는 조회는 3개월 이내)·`corp_cls`·`pblntf_detail_ty`·`limit`·`gap_sec`. 서식 코드(`DOCUMENT-NAME@ACODE`)에 `mappings.documents` 항목이 있으면 텍스트 행 대신 결정적 행(`opendart:docmap:<rcept_no>:<항목>[:<행>]`, `fields`=노드 `type`·속성 / 엣지 `rel_type`·`from_keys`·`to_keys`·속성)을 만든다(`pipeline.opendart.doc_mapping`; 컴파일 산출물 `document_mappings`+`extract_schema`를 `fetch-source`가 직접 컴파일해 사용). `when` 조건 불일치·값이 `-`·빈값이면 null → 속성 생략, id 키가 null이면 그 항목(과 종속 엣지) 생략. XML 본문의 비이스케이프 `&`·한글 꺾쇠(`<…>`)는 정제 후 파싱하고, 그래도 깨지거나 매핑이 없으면 기존 텍스트 행. 목록 JSON(`<out-dir>/raw/list/list_*.json`)과 ZIP(`<out-dir>/raw/document/<rcept_no>.zip`)은 저장되어 재실행 시 재사용하고, `020`이면 받은 만큼만 남기고 멈춘다.  
당일 목록·원문: [../puppy/docs/today-filings.md](../puppy/docs/today-filings.md).  
수집 사용법: [data/README.md](../../../../data/README.md).

샘플 기본값: `corp_codes: ["00126380"]`, `bsns_year: "2025"`, `reprt_code: "11011"`.

## Commands (문서 예시)

`--sources` 생략 시 기본 = `tenants/<tenant_id>/stores/<store_id>/sources.yaml` (`store_id` 기본 `hydra`).

```bash
.venv/bin/python -m pipeline.fetch_source \
  --tenant-id dart \
  --out-dir data/opendart
```
