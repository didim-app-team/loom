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
