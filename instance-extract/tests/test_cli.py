import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "cli.py"
FIXTURE = ROOT / "fixtures"
QUOTE = "Ada p1 works at Acme o1."


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        check=False,
        capture_output=True,
        text=True,
        env=merged,
    )


def load_json(path: Path) -> dict:
    return json.loads(path.read_text())


def write_json(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    return path


def error_codes(payload: dict) -> set[str]:
    return {issue["code"] for issue in payload["issues"] if issue["severity"] == "error"}


class FakeLlm:
    def __init__(self, content: dict):
        self.content = content
        self.bodies: list[dict] = []
        self.server = HTTPServer(("127.0.0.1", 0), self._handler())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def _handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode())
                outer.bodies.append(body)
                payload = json.dumps(
                    {"choices": [{"message": {"content": json.dumps(outer.content, ensure_ascii=False)}}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format, *args):
                return

        return Handler

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.thread.join()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    def env(self) -> dict[str, str]:
        return {
            "LOOM_LLM_BASE_URL": self.base_url,
            "LOOM_LLM_API_KEY": "test-key",
            "LOOM_LLM_MODEL": "fake-model",
        }


def extract(tmp_path: Path, llm: FakeLlm, *extra: str) -> subprocess.CompletedProcess[str]:
    return run(
        "extract",
        "--tenant",
        "demo",
        "--ontology",
        str(FIXTURE / "ontology.json"),
        "--source",
        str(FIXTURE / "note.txt"),
        "--out-dir",
        str(tmp_path),
        *extra,
        env=llm.env(),
    )


def test_extract_reads_source_and_calls_llm_with_ontology(tmp_path: Path):
    with FakeLlm(load_json(FIXTURE / "llm_response.json")) as llm:
        result = extract(tmp_path, llm)
        assert result.returncode == 0, result.stderr + result.stdout
        assert llm.bodies, "CLI must call the LLM"
        prompt = json.dumps(llm.bodies[0], ensure_ascii=False)
        assert "Person" in prompt and "WORKS_AT" in prompt
        assert QUOTE in prompt
        assert "Example JSON" in prompt
        assert "id_keys" in prompt and "quote" in prompt
        assert '"required": true' not in prompt
        assert llm.bodies[0]["model"] == "fake-model"
    instances = load_json(tmp_path / "instances.json")
    assert instances["tenant_id"] == "demo"
    names = {(row["type"], row["id_keys"]["ext_id"]) for row in instances["entities"]}
    assert names == {("Person", "p1"), ("Organization", "o1")}
    report = json.loads(result.stdout)
    assert report["ok"] is True
    assert any(issue["code"] == "quote_not_in_source" and issue["severity"] == "warning" for issue in report["issues"])
    assert "WORKS_AT" in (tmp_path / "relationships.csv").read_text()
    assert QUOTE in (tmp_path / "entities.csv").read_text()


def test_extract_accepts_yaml_ontology(tmp_path: Path):
    with FakeLlm(load_json(FIXTURE / "llm_response.json")) as llm:
        result = run(
            "extract",
            "--tenant",
            "demo",
            "--ontology",
            str(FIXTURE / "ontology.yaml"),
            "--source",
            str(FIXTURE / "note.txt"),
            "--out-dir",
            str(tmp_path),
            env=llm.env(),
        )
    assert result.returncode == 0, result.stderr + result.stdout
    assert load_json(tmp_path / "instances.json")["ontology_version"] == "0.1.0"


def test_extract_loads_ontology_over_http(tmp_path: Path):
    body = json.loads((FIXTURE / "ontology.json").read_text())
    body["revision"] = 3

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/api/tenants/demo/ontology":
                self.send_error(404)
                return
            payload = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with FakeLlm(load_json(FIXTURE / "llm_response.json")) as llm:
            result = run(
                "extract",
                "--tenant",
                "demo",
                "--ontology-url",
                f"http://127.0.0.1:{server.server_port}",
                "--source",
                str(FIXTURE / "note.txt"),
                "--out-dir",
                str(tmp_path),
                env=llm.env(),
            )
    finally:
        server.shutdown()
        thread.join()
    assert result.returncode == 0, result.stderr + result.stdout
    assert "revision" not in load_json(tmp_path / "instances.json")


def test_extract_requires_llm_credentials(tmp_path: Path):
    result = run(
        "extract",
        "--tenant",
        "demo",
        "--ontology",
        str(FIXTURE / "ontology.json"),
        "--source",
        str(FIXTURE / "note.txt"),
        "--out-dir",
        str(tmp_path),
        env={"LOOM_LLM_API_KEY": "", "LOOM_LLM_BASE_URL": "http://127.0.0.1:9"},
    )
    assert result.returncode == 2
    assert "LOOM_LLM_API_KEY" in result.stderr


def test_validate_accepts_pilot_instances():
    result = run(
        "validate",
        "--ontology",
        str(FIXTURE / "ontology.json"),
        "--instances",
        str(FIXTURE / "instances.json"),
        "--source",
        str(FIXTURE / "note.txt"),
    )
    assert result.returncode == 0, result.stderr + result.stdout
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["issues"] == []


def _validate_mutated(tmp_path: Path, mutator) -> dict:
    payload = load_json(FIXTURE / "instances.json")
    mutator(payload)
    path = write_json(tmp_path / "bad.json", payload)
    result = run(
        "validate",
        "--ontology",
        str(FIXTURE / "ontology.json"),
        "--instances",
        str(path),
        "--source",
        str(FIXTURE / "note.txt"),
    )
    assert result.returncode == 1, result.stderr + result.stdout
    report = json.loads(result.stdout)
    assert report["ok"] is False
    for issue in report["issues"]:
        assert {"code", "path", "severity", "message"} <= set(issue)
    return report


def test_validate_rejects_unknown_type(tmp_path: Path):
    report = _validate_mutated(tmp_path, lambda doc: doc["entities"][0].update({"type": "Alien"}))
    assert "unknown_type" in error_codes(report)


def test_validate_rejects_missing_id_keys(tmp_path: Path):
    def mutate(doc):
        doc["entities"][0]["id_keys"] = {}
        doc["entities"][0]["properties"].pop("ext_id")

    report = _validate_mutated(tmp_path, mutate)
    assert "missing_id_keys" in error_codes(report)


def test_validate_rejects_endpoint_type_mismatch(tmp_path: Path):
    def mutate(doc):
        doc["relationships"][0]["from"] = {"type": "Organization", "id_keys": {"ext_id": "o1"}}

    report = _validate_mutated(tmp_path, mutate)
    assert "endpoint_type_mismatch" in error_codes(report)


def test_validate_rejects_missing_required(tmp_path: Path):
    report = _validate_mutated(tmp_path, lambda doc: doc["entities"][0]["properties"].pop("ext_id"))
    assert "missing_required" in error_codes(report)


def test_validate_rejects_ontology_version_mismatch(tmp_path: Path):
    report = _validate_mutated(tmp_path, lambda doc: doc.update({"ontology_version": "9.9.9"}))
    assert "ontology_version_mismatch" in error_codes(report)


def test_export_writes_entity_and_relationship_csv(tmp_path: Path):
    result = run(
        "export",
        "--instances",
        str(FIXTURE / "instances.json"),
        "--out-dir",
        str(tmp_path),
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert (tmp_path / "entities.csv").is_file()
    assert (tmp_path / "relationships.csv").is_file()


def test_usage_error_exits_2():
    result = run()
    assert result.returncode == 2


def test_chunk_text_packs_short_paragraphs():
    sys.path.insert(0, str(ROOT / "scripts"))
    from extract_lib import chunk_text

    text = "접수번호 1\n\n회사명 이지스\n\n고유번호 01211889\n\n" + ("가" * 30)
    chunks = chunk_text(text, limit=40)
    assert chunks[0] == "접수번호 1\n\n회사명 이지스\n\n고유번호 01211889"
    assert chunks[1] == "가" * 30
    assert all(len(chunk) <= 40 for chunk in chunks)


DART = FIXTURE / "dart"
DART_XML = DART / "20261217000588.xml"
DART_E005 = DART / "20261217000585.xml"


def test_default_loader_keeps_text_and_xml_raw():
    sys.path.insert(0, str(ROOT / "scripts"))
    from sources import load_source

    assert load_source("demo", FIXTURE / "note.txt") == (FIXTURE / "note.txt").read_text()
    raw = DART_XML.read_text()
    assert load_source("demo", DART_XML) == raw
    assert "<TE" in load_source("demo", DART_XML)


def test_dart_loader_keeps_table_rows_and_receipt():
    sys.path.insert(0, str(ROOT / "scripts"))
    from sources import load_source

    text = load_source("dart", DART_XML)
    assert "<TE" not in text
    assert "접수번호: 20261217000588" in text
    assert "고유번호: 01211889" in text
    assert "성명(명칭) | 윤정식" in text
    assert "720507" in text
    assert "보고자와 회사 & 관계" in text


def test_dart_loader_reads_zip(tmp_path: Path):
    sys.path.insert(0, str(ROOT / "scripts"))
    import zipfile
    from sources import load_source

    archive = tmp_path / "20261217000588.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.write(DART_XML, arcname="20261217000588.xml")
    text = load_source("dart", archive)
    assert "성명(명칭) | 윤정식" in text
    assert "접수번호: 20261217000588" in text


def test_dart_extract_seeds_coded_cells(tmp_path: Path):
    with FakeLlm({"entities": [], "relationships": []}) as llm:
        result = run(
            "extract",
            "--tenant",
            "dart",
            "--ontology",
            str(DART / "ontology.json"),
            "--source",
            str(DART_XML),
            "--out-dir",
            str(tmp_path),
            env=llm.env(),
        )
        assert result.returncode == 0, result.stderr + result.stdout
        prompt = json.dumps(llm.bodies[0], ensure_ascii=False)
        assert "성명(명칭) | 윤정식" in prompt
        assert "<TE" not in prompt
    instances = load_json(tmp_path / "instances.json")
    people = {row["id_keys"]["ext_id"]: row for row in instances["entities"] if row["type"] == "Person"}
    orgs = {row["id_keys"]["ext_id"]: row for row in instances["entities"] if row["type"] == "Organization"}
    filings = {row["id_keys"]["ext_id"]: row for row in instances["entities"] if row["type"] == "Filing"}
    assert people["01211889:윤정식:197205"]["properties"]["name"] == "윤정식"
    assert people["01211889:윤정식:197205"]["properties"]["birth_ym"] == "197205"
    assert orgs["01211889"]["properties"]["name"] == "(주)이지스"
    assert orgs["01211889"]["properties"]["stock_code"] == "261520"
    assert filings["20261217000588"]["properties"]["form"] == "임원ㆍ주요주주 특정증권등 소유상황보고서"
    rels = {(row["type"], row["from"]["id_keys"]["ext_id"], row["to"]["id_keys"]["ext_id"]) for row in instances["relationships"]}
    assert ("OFFICER_OF", "01211889:윤정식:197205", "01211889") in rels
    assert ("FILED_BY", "20261217000588", "01211889") in rels
    officer = next(row for row in instances["relationships"] if row["type"] == "OFFICER_OF")
    assert officer["properties"]["position"] == "이사"


def test_dart_extract_seeds_independent_director(tmp_path: Path):
    with FakeLlm({"entities": [], "relationships": []}) as llm:
        result = run(
            "extract",
            "--tenant",
            "dart",
            "--ontology",
            str(DART / "ontology.json"),
            "--source",
            str(DART_E005),
            "--out-dir",
            str(tmp_path),
            env=llm.env(),
        )
    assert result.returncode == 0, result.stderr + result.stdout
    instances = load_json(tmp_path / "instances.json")
    people = {row["id_keys"]["ext_id"]: row for row in instances["entities"] if row["type"] == "Person"}
    assert people["00161426:최현만:196108"]["properties"]["name"] == "최현만"
    assert people["00161426:최현만:196108"]["properties"]["birth_ym"] == "196108"
    assert "김재교" not in {row["properties"].get("name") for row in instances["entities"]}
    rels = {(row["type"], row["from"]["id_keys"]["ext_id"], row["to"]["id_keys"]["ext_id"]) for row in instances["relationships"]}
    assert ("OFFICER_OF", "00161426:최현만:196108", "00161426") in rels
    assert ("FILED_BY", "20261217000585", "00161426") in rels


def test_dart_validate_uses_loaded_text(tmp_path: Path):
    with FakeLlm({"entities": [], "relationships": []}) as llm:
        extracted = run(
            "extract",
            "--tenant",
            "dart",
            "--ontology",
            str(DART / "ontology.json"),
            "--source",
            str(DART_XML),
            "--out-dir",
            str(tmp_path),
            env=llm.env(),
        )
    assert extracted.returncode == 0, extracted.stderr + extracted.stdout
    result = run(
        "validate",
        "--tenant",
        "dart",
        "--ontology",
        str(DART / "ontology.json"),
        "--instances",
        str(tmp_path / "instances.json"),
        "--source",
        str(DART_XML),
    )
    assert result.returncode == 0, result.stderr + result.stdout
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert not any(issue["code"] == "quote_not_in_source" for issue in payload["issues"])


def dart_seed(tmp_path: Path, xml: str, ontology: dict) -> tuple[dict, dict]:
    sys.path.insert(0, str(ROOT / "scripts"))
    from sources import load_source, seed_instances

    path = tmp_path / "20261217000588.xml"
    path.write_text(xml)
    text = load_source("dart", path)
    seed = seed_instances("dart", ontology, path, text)
    for row in seed["entities"] + seed["relationships"]:
        assert row["evidence"][0]["quote"] in text
    entities = {(row["type"], row["id_keys"]["ext_id"]): row["properties"] for row in seed["entities"]}
    rels = {(row["type"], row["from"]["id_keys"]["ext_id"]): row["properties"] for row in seed["relationships"]}
    return entities, rels


def dart_ontology() -> dict:
    ontology = load_json(DART / "ontology.json")
    officer = ontology["relationships"][0]["properties"]
    officer += [
        {"name": "registered", "type": "bool"},
        {"name": "appointed_at", "type": "date"},
        {"name": "resigned_at", "type": "date"},
        {"name": "reason", "type": "string"},
        {"name": "status", "type": "string"},
    ]
    stake = [{"name": "holder_role", "type": "string"}, {"name": "as_of", "type": "date"}]
    ontology["relationships"] += [
        {"name": "HOLDS_STAKE", "from": "Organization", "to": "Organization", "properties": stake},
        {"name": "PERSON_HOLDS_STAKE", "from": "Person", "to": "Organization", "properties": stake},
    ]
    return ontology


def test_dart_seed_reads_officer_details(tmp_path: Path):
    _, rels = dart_seed(tmp_path, DART_XML.read_text(), dart_ontology())
    assert rels[("OFFICER_OF", "01211889:윤정식:197205")] == {
        "position": "이사",
        "registered": False,
        "appointed_at": "2021-02-26",
    }


def test_dart_seed_treats_corporate_reporter_as_organization(tmp_path: Path):
    stake = (
        '<TR><TU AUNIT="MAIN_SH" AUNITVALUE="1">10%이상주주</TU>'
        '<TU AUNIT="RPT_REF_DT" AUNITVALUE="20261217">2026년 12월 17일</TU></TR></TABLE>'
    )
    xml = DART_XML.read_text().replace("</TABLE>", stake)
    _, rels = dart_seed(tmp_path, xml, dart_ontology())
    assert rels[("PERSON_HOLDS_STAKE", "01211889:윤정식:197205")] == {"holder_role": "10%이상주주", "as_of": "2026-12-17"}

    corporate = (
        xml.replace('AUNITVALUE="D">개인(국내)', 'AUNITVALUE="I">국내법인')
        .replace("윤정식", "에코볼트(주)")
        .replace("720507", "124-86-26275")
    )
    entities, rels = dart_seed(tmp_path, corporate, dart_ontology())
    assert not any(kind == "Person" for kind, _ in entities)
    assert entities[("Organization", "I:124-86-26275")]["name"] == "에코볼트(주)"
    assert rels[("HOLDS_STAKE", "I:124-86-26275")]["holder_role"] == "10%이상주주"

    entities, rels = dart_seed(tmp_path, corporate, load_json(DART / "ontology.json"))
    assert ("Organization", "I:124-86-26275") not in entities
    assert not any(kind == "OFFICER_OF" for kind, _ in rels)


def test_dart_seed_reads_every_elected_and_dismissed_director(tmp_path: Path):
    rows = (
        '<TR><TE ACODE="DSM_NM">한지수</TE><TU AUNIT="DSM_BTH" AUNITVALUE="196108">1961년 08월</TU>'
        '<TU AUNIT="TRM_END_DT" AUNITVALUE="20261217">2026년 12월 17일</TU><TE ACODE="DSM_RSN">일신상의 사유</TE></TR>'
        '<TR><TE ACODE="ELC_NM">송준호</TE><TU AUNIT="ELC_BTH" AUNITVALUE="197309">1973년 09월</TU>'
        '<TU AUNIT="TRM_BGN_DT" AUNITVALUE="20261218">2026년 12월 18일</TU><TU AUNIT="ELC_GBN" AUNITVALUE="1">신규선임</TU></TR>'
        "</TABLE>\n</SECTION-1>"
    )
    xml = DART_E005.read_text().replace("</TABLE>\n</SECTION-1>", rows)
    entities, rels = dart_seed(tmp_path, xml, dart_ontology())
    people = {key for kind, key in entities if kind == "Person"}
    assert people == {"00161426:최현만:196108", "00161426:한지수:196108", "00161426:송준호:197309"}
    assert rels[("OFFICER_OF", "00161426:한지수:196108")] == {
        "position": "독립이사",
        "resigned_at": "2026-12-17",
        "reason": "일신상의 사유",
        "status": "전직",
    }
    assert rels[("OFFICER_OF", "00161426:송준호:197309")] == {
        "position": "독립이사",
        "appointed_at": "2026-12-18",
        "reason": "신규선임",
        "status": "현직",
    }
