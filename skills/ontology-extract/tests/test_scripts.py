import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "scripts" / "profile_tabular.py"
QUOTES = ROOT / "scripts" / "check_quotes.py"
FIXTURE = ROOT / "fixtures" / "people.csv"


def run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def test_profile_tabular_reads_keys_and_types():
    result = run(PROFILE, str(FIXTURE))
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    names = {col["name"]: col for col in payload["columns"]}
    assert names["ext_id"]["inferred_type"] == "string"
    assert names["age"]["inferred_type"] == "int"
    assert names["hired_on"]["inferred_type"] == "date"
    assert "ext_id" in payload["key_candidates"]
    assert payload["row_count"] == 2
    assert payload["sample"][0]["ext_id"] == "p1"


def test_check_quotes_keeps_only_substrings():
    source = ROOT / "fixtures" / "note.txt"
    quotes = ROOT / "fixtures" / "quotes.json"
    result = run(QUOTES, str(source), str(quotes))
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["kept"] == ["Ada works at Acme"]
    assert payload["dropped"] == ["invented quote"]
