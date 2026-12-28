# instance-extract — DESIGN

비정형 인스턴스 추출 CLI **내부** 설계. 계약 형태와 검증 규칙은 [ARCHITECTURE.md](../ARCHITECTURE.md) §8.

## Commands

```bash
python3 -m venv .venv
.venv/bin/python -m pip install pytest pyyaml
.venv/bin/python -m pytest instance-extract/tests
LOOM_LLM_BASE_URL=http://127.0.0.1:11434/v1 LOOM_LLM_API_KEY=ollama LOOM_LLM_MODEL=qwen4:35b-a3b-nvfp4 .venv/bin/python instance-extract/scripts/cli.py extract --tenant demo --ontology instance-extract/fixtures/ontology.json --source instance-extract/fixtures/note.txt --out-dir /tmp/loom-instances
.venv/bin/python instance-extract/scripts/cli.py validate --ontology instance-extract/fixtures/ontology.json --instances instance-extract/fixtures/instances.json --source instance-extract/fixtures/note.txt
LOOM_LLM_BASE_URL=http://127.0.0.1:11434/v1 LOOM_LLM_API_KEY=ollama LOOM_LLM_MODEL=qwen4:35b-a3b-nvfp4 .venv/bin/python instance-extract/scripts/cli.py extract --tenant dart --ontology instance-extract/fixtures/dart/ontology.json --source instance-extract/fixtures/dart/20261217000588.xml --out-dir /tmp/loom-dart
.venv/bin/python instance-extract/scripts/cli.py validate --tenant dart --ontology instance-extract/fixtures/dart/ontology.json --instances /tmp/loom-dart/instances.json --source instance-extract/fixtures/dart/20261217000588.xml
```

## 역할

원문을 읽고 현재 온톨로지를 제약으로 인스턴스를 뽑는다. 도메인 JSON을 정본으로 내고 CSV로보기도 한다. 저장 없이 검증한다. 그래프 DB에는 쓰지 않는다.

## 폴더

```
instance-extract/
  DESIGN.md
  scripts/
    cli.py
    extract_lib.py
    sources.py
    adapters/
      dart.py
  fixtures/
    dart/
  tests/
```

## 입력

- 비정형 텍스트 파일. `--tenant dart`이면 dart4 XML 또는 ZIP
- 현재 온톨로지: 로컬 JSON/YAML, `GET /api/tenants/{tid}/ontology`, 저장한 MCP Resource JSON
- 모델: `LOOM_LLM_BASE_URL`(기본 `https://api.openai.com/v1`), `LOOM_LLM_API_KEY`, `LOOM_LLM_MODEL`(기본 `gpt-4o-mini`). 로컬 파일럿은 Ollama `http://127.0.0.1:11434/v1`, 키 `ollama`, 모델 `qwen4:35b-a3b-nvfp4`

## 파이프라인

1. `load_source(tenant_id, path)`가 원문을 텍스트로 만든다. 기본 로더는 파일을 그대로 읽는다. `dart` 로더는 XML/ZIP을 관대하게 파싱해 제목·문단·표 행(` | `)을 남기고, `COMPANY-NAME@AREGCIK`·`TE@ACODE`·`TU@AUNITVALUE`처럼 코드가 있는 칸은 현재 온톨로지에 있는 타입만 규칙으로 인스턴스를 만든다. 파일명 14자리가 있으면 `접수번호` 줄에 넣는다.
   `dart` 규칙 추출은 문서 코드 `00634`(임원·주요주주 소유보고)와 `12020`(독립이사 선임·해임)에서 인물을 만든다. `Person.ext_id`는 `{corp_code}:{name}:{birth_ym}`이고 `birth_ym`은 `YYYYMM`이다. `00634`는 보고자 구분 `IFR_TP`가 개인(`D`·`F`)일 때만 `Person`을 만들고, 등기·비등기 임원이면 `OFFICER_OF`, 주요주주면 `PERSON_HOLDS_STAKE`를 잇는다. 법인·단체 주요주주는 `{IFR_TP}:{IFR_ID2}`인 `Organization`으로 만들어 `HOLDS_STAKE`로 잇는다. `12020`은 선임(`ELC_*`)과 해임·퇴임(`DSM_*`) 행마다 인물과 `OFFICER_OF`를 만든다. 온톨로지에 있는 타입과 속성만 내고 `date`·`bool`은 그 타입으로 바꾼다.
2. 그 텍스트를 빈 줄로 나눈 뒤, 짧은 단락은 길이 상한까지 이어 붙인다. 상한을 넘는 단락만 자른다.
3. 청크마다 chat completions를 호출한다. 프롬프트는 온톨로지를 타입·`id_keys`·속성·관계 끝점 목록으로 평평하게 적고, 출력 JSON 예시를 붙인다. 중첩 온톨로지 JSON은 작은 모델이 출력 스키마와 섞으므로 넣지 않는다.
4. 규칙 추출과 청크 결과를 합친다. 같은 타입·`id_keys` 엔티티는 규칙 추출을 남긴다.
5. `id_keys`는 추출된 `properties`의 원천 키로 채운다. 모델이 새 식별자를 만들게 하지 않는다.
6. `quote`가 로더 텍스트 substring이 아닌 행은 버리고 warning을 남긴다.
7. 온톨로지 dry-run 검증 후 `instances.json`, `entities.csv`, `relationships.csv`를 쓴다.

테스트는 가짜 chat completions 서버를 쓴다. 라이브 모델 호출은 테스트에 넣지 않는다.

## 출력

- `instances.json` 정본
- `entities.csv`, `relationships.csv`. 중첩 필드는 JSON 문자열
- 검증 `issues[]`. error가 있으면 종료 코드 1

## 비책임

온톨로지 초안·PUT, 그래프 DB 쓰기, 스토어 라벨 rewrite, 백엔드 `/validate`. dart 원문 다운로드와 XBRL 재무 파싱.
