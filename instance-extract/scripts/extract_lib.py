"""Instance extract pipeline helpers."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from sources import load_source, seed_instances

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

CHUNK_LIMIT = 4000


def issue(code: str, path: str, severity: str, message: str) -> dict:
    return {"code": code, "path": path, "severity": severity, "message": message}


def strip_revision(doc: dict) -> dict:
    out = dict(doc)
    out.pop("revision", None)
    return out


def load_ontology_file(path: Path) -> dict:
    text = path.read_text()
    suffix = path.suffix.lower()
    if suffix == ".json":
        doc = json.loads(text)
    elif suffix in {".yaml", ".yml"}:
        if yaml is None:
            raise RuntimeError("PyYAML is required to read YAML ontology files")
        doc = yaml.safe_load(text)
    else:
        raise ValueError(f"unsupported ontology file: {path}")
    if not isinstance(doc, dict):
        raise ValueError("ontology document must be an object")
    return strip_revision(doc)


def load_ontology_url(base_url: str, tenant_id: str) -> dict:
    url = base_url.rstrip("/") + f"/api/tenants/{tenant_id}/ontology"
    try:
        with urlopen(url) as response:
            doc = json.loads(response.read().decode())
    except URLError as exc:
        raise RuntimeError(f"failed to GET ontology: {exc}") from exc
    if not isinstance(doc, dict):
        raise ValueError("ontology document must be an object")
    return strip_revision(doc)


def load_json(path: Path) -> dict:
    doc = json.loads(path.read_text())
    if not isinstance(doc, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return doc


def source_map(paths: list[Path], tenant_id: str = "") -> dict[str, str]:
    mapping: dict[str, str] = {}
    for path in paths:
        text = load_source(tenant_id, path)
        mapping[str(path)] = text
        mapping[path.name] = text
    return mapping


def chunk_text(text: str, limit: int = CHUNK_LIMIT) -> list[str]:
    parts = [part.strip() for part in text.split("\n\n") if part.strip()]
    if not parts:
        parts = [text]
    chunks: list[str] = []
    buf = ""

    def flush() -> None:
        nonlocal buf
        if buf:
            chunks.append(buf)
            buf = ""

    for part in parts:
        if len(part) > limit:
            flush()
            for start in range(0, len(part), limit):
                chunks.append(part[start : start + limit])
            continue
        candidate = part if not buf else f"{buf}\n\n{part}"
        if len(candidate) <= limit:
            buf = candidate
            continue
        flush()
        buf = part
    flush()
    return chunks


def llm_settings() -> tuple[str, str, str]:
    api_key = os.environ.get("LOOM_LLM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("LOOM_LLM_API_KEY is required")
    base = os.environ.get("LOOM_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LOOM_LLM_MODEL", "gpt-4o-mini")
    return base, api_key, model


def parse_model_json(content: str) -> dict:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(line for line in lines if not line.startswith("```")).strip()
    doc = json.loads(text)
    if not isinstance(doc, dict):
        raise RuntimeError("model output must be a JSON object")
    return doc


def ontology_brief(ontology: dict) -> str:
    lines = ["Allowed entity types:"]
    for entity in ontology.get("entities") or []:
        keys = ", ".join(entity.get("id_keys") or [])
        props = ", ".join(prop["name"] for prop in entity.get("properties") or [])
        lines.append(f"- {entity['name']}: id_keys {keys}; properties {props}")
    lines.append("Allowed relationships:")
    for rel in ontology.get("relationships") or []:
        lines.append(f"- {rel['name']}: from {rel['from']} to {rel['to']}")
    return "\n".join(lines)


def example_payload(ontology: dict, source_name: str) -> tuple[str, dict]:
    entities = []
    by_type: dict[str, dict] = {}
    for index, entity in enumerate(ontology.get("entities") or [], start=1):
        ident = f"ex{index}"
        props = {}
        id_keys = {}
        for key in entity.get("id_keys") or []:
            id_keys[key] = ident
            props[key] = ident
        for prop in entity.get("properties") or []:
            props.setdefault(prop["name"], f"Ex{entity['name']}")
        row = {
            "type": entity["name"],
            "id_keys": id_keys,
            "properties": props,
            "evidence": [{"source": source_name, "quote": "EXAMPLE_QUOTE"}],
        }
        entities.append(row)
        by_type[entity["name"]] = row
    relationships = []
    text_parts = []
    for rel in ontology.get("relationships") or []:
        src = by_type.get(rel["from"])
        dst = by_type.get(rel["to"])
        if not src or not dst:
            continue
        text_parts.append(
            f"{src['properties'].get('name', src['type'])} {next(iter(src['id_keys'].values()), 'ex')} works at "
            f"{dst['properties'].get('name', dst['type'])} {next(iter(dst['id_keys'].values()), 'ex')}."
        )
        relationships.append(
            {
                "type": rel["name"],
                "from": {"type": src["type"], "id_keys": src["id_keys"]},
                "to": {"type": dst["type"], "id_keys": dst["id_keys"]},
                "properties": {},
                "evidence": [{"source": source_name, "quote": "EXAMPLE_QUOTE"}],
            }
        )
    if not text_parts:
        text_parts = [
            f"{row['properties'].get('name', row['type'])} {next(iter(row['id_keys'].values()), 'ex')}."
            for row in entities
        ]
    example_text = " ".join(text_parts) if text_parts else "Example ex1."
    for row in entities:
        row["evidence"][0]["quote"] = example_text
    for row in relationships:
        row["evidence"][0]["quote"] = example_text
    return example_text, {"entities": entities, "relationships": relationships}


def build_extract_prompt(ontology: dict, source_name: str, chunk: str) -> str:
    example_text, example_json = example_payload(ontology, source_name)
    return (
        "Extract graph instances from TEXT.\n\n"
        f"{ontology_brief(ontology)}\n\n"
        "Rules:\n"
        "- Reply with one JSON object only. No markdown.\n"
        "- Use exactly these keys: entities, relationships.\n"
        "- Each entity has: type, id_keys, properties, evidence.\n"
        "- Each relationship has: type, from, to, properties, evidence.\n"
        "- from/to have: type, id_keys.\n"
        "- id_keys and properties are objects, not lists.\n"
        "- evidence is a list of objects with source and quote.\n"
        "- quote MUST be copied exactly from TEXT, including punctuation.\n"
        "- Copy ids and names from TEXT. Do not invent ids.\n"
        f"- source must be {source_name}.\n\n"
        "Example TEXT:\n"
        f"{example_text}\n"
        "Example JSON:\n"
        f"{json.dumps(example_json, ensure_ascii=False)}\n\n"
        "TEXT:\n"
        f"{chunk.strip()}\n"
    )


def extract_chunk(ontology: dict, source_name: str, chunk: str) -> dict:
    base, api_key, model = llm_settings()
    body = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You extract ontology instances. Output JSON only."},
            {"role": "user", "content": build_extract_prompt(ontology, source_name, chunk)},
        ],
    }
    request = Request(
        f"{base}/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request) as response:
            payload = json.loads(response.read().decode())
    except HTTPError as exc:
        raise RuntimeError(f"LLM request failed: {exc}") from exc
    except URLError as exc:
        raise RuntimeError(f"LLM request failed: {exc}") from exc
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("LLM response missing message content") from exc
    return parse_model_json(content)


def entity_identity(row: dict) -> tuple[str, tuple[tuple[str, str], ...]]:
    keys = row.get("id_keys") or {}
    if not keys:
        keys = {k: v for k, v in (row.get("properties") or {}).items() if k.endswith("_id") or k == "ext_id"}
    return str(row.get("type")), tuple(sorted((str(k), str(v)) for k, v in keys.items()))


def merge_extractions(parts: list[dict]) -> dict:
    entities: list[dict] = []
    seen: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
    relationships: list[dict] = []
    for part in parts:
        for row in part.get("entities") or []:
            ident = entity_identity(row)
            if ident[1] and ident in seen:
                continue
            if ident[1]:
                seen.add(ident)
            entities.append(row)
        relationships.extend(part.get("relationships") or [])
    return {"entities": entities, "relationships": relationships}


def fill_id_keys(entity: dict, ontology: dict) -> dict:
    row = dict(entity)
    props = dict(row.get("properties") or {})
    row["properties"] = props
    spec = next((item for item in ontology.get("entities") or [] if item.get("name") == row.get("type")), None)
    keys = dict(row.get("id_keys") or {})
    if spec:
        for key in spec.get("id_keys") or []:
            if key not in keys and key in props and props[key] not in (None, ""):
                keys[key] = props[key]
    row["id_keys"] = keys
    return row


def quotes_hold(row: dict, sources: dict[str, str]) -> bool:
    evidence = row.get("evidence") or []
    if not evidence:
        return False
    for item in evidence:
        quote = item.get("quote") or ""
        source_name = item.get("source") or ""
        text = sources.get(source_name)
        if not quote or text is None or quote not in text:
            return False
    return True


def drop_bad_quotes(instances: dict, sources: dict[str, str]) -> tuple[dict, list[dict]]:
    issues: list[dict] = []
    kept = {
        "tenant_id": instances.get("tenant_id"),
        "ontology_version": instances.get("ontology_version"),
        "entities": [],
        "relationships": [],
    }
    for index, row in enumerate(instances.get("entities") or []):
        if quotes_hold(row, sources):
            kept["entities"].append(row)
        else:
            issues.append(
                issue(
                    "quote_not_in_source",
                    f"entities[{index}].evidence",
                    "warning",
                    "quote is not a source substring; row dropped",
                )
            )
    for index, row in enumerate(instances.get("relationships") or []):
        if quotes_hold(row, sources):
            kept["relationships"].append(row)
        else:
            issues.append(
                issue(
                    "quote_not_in_source",
                    f"relationships[{index}].evidence",
                    "warning",
                    "quote is not a source substring; row dropped",
                )
            )
    return kept, issues


def entity_index(entities: list[dict]) -> dict[tuple[str, tuple[tuple[str, str], ...]], dict]:
    index = {}
    for row in entities:
        keys = tuple(sorted((str(k), str(v)) for k, v in (row.get("id_keys") or {}).items()))
        index[(row.get("type"), keys)] = row
    return index


def endpoint_key(endpoint: dict) -> tuple[str, tuple[tuple[str, str], ...]]:
    keys = tuple(sorted((str(k), str(v)) for k, v in (endpoint.get("id_keys") or {}).items()))
    return endpoint.get("type"), keys


def validate_instances(instances: dict, ontology: dict) -> list[dict]:
    issues: list[dict] = []
    if instances.get("ontology_version") != ontology.get("ontology_version"):
        issues.append(
            issue(
                "ontology_version_mismatch",
                "ontology_version",
                "error",
                "instance ontology_version does not match the ontology used for checking",
            )
        )
    entity_types = {item["name"]: item for item in ontology.get("entities") or []}
    rel_types = {item["name"]: item for item in ontology.get("relationships") or []}

    for index, row in enumerate(instances.get("entities") or []):
        path = f"entities[{index}]"
        spec = entity_types.get(row.get("type"))
        if spec is None:
            issues.append(issue("unknown_type", f"{path}.type", "error", "type is not in the ontology"))
            continue
        id_keys = row.get("id_keys") or {}
        props = row.get("properties") or {}
        for key in spec.get("id_keys") or []:
            if key not in id_keys or id_keys[key] in (None, ""):
                issues.append(issue("missing_id_keys", f"{path}.id_keys.{key}", "error", f"id_keys {key} is required"))
        for prop in spec.get("properties") or []:
            if prop.get("required") and (prop["name"] not in props or props[prop["name"]] in (None, "")):
                issues.append(
                    issue("missing_required", f"{path}.properties.{prop['name']}", "error", f"required property {prop['name']} is missing")
                )

    kept_entities = entity_index(instances.get("entities") or [])
    for index, row in enumerate(instances.get("relationships") or []):
        path = f"relationships[{index}]"
        spec = rel_types.get(row.get("type"))
        if spec is None:
            issues.append(issue("unknown_type", f"{path}.type", "error", "type is not in the ontology"))
            continue
        props = row.get("properties") or {}
        for prop in spec.get("properties") or []:
            if prop.get("required") and (prop["name"] not in props or props[prop["name"]] in (None, "")):
                issues.append(
                    issue("missing_required", f"{path}.properties.{prop['name']}", "error", f"required property {prop['name']} is missing")
                )
        for end_name, expected in (("from", spec.get("from")), ("to", spec.get("to"))):
            endpoint = row.get(end_name) or {}
            if endpoint.get("type") != expected:
                issues.append(
                    issue(
                        "endpoint_type_mismatch",
                        f"{path}.{end_name}.type",
                        "error",
                        f"{end_name} type must be {expected}",
                    )
                )
                continue
            if endpoint_key(endpoint) not in kept_entities:
                issues.append(
                    issue(
                        "endpoint_type_mismatch",
                        f"{path}.{end_name}",
                        "error",
                        f"{end_name} does not match an extracted entity",
                    )
                )
    return issues


def report(issues: list[dict]) -> dict:
    errors = [item for item in issues if item["severity"] == "error"]
    return {"ok": not errors, "issues": issues}


def write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def export_csv(instances: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "entities.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["type", "id_keys", "properties", "evidence"])
        writer.writeheader()
        for row in instances.get("entities") or []:
            writer.writerow(
                {
                    "type": row.get("type", ""),
                    "id_keys": json.dumps(row.get("id_keys") or {}, ensure_ascii=False),
                    "properties": json.dumps(row.get("properties") or {}, ensure_ascii=False),
                    "evidence": json.dumps(row.get("evidence") or [], ensure_ascii=False),
                }
            )
    with (out_dir / "relationships.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["type", "from", "to", "properties", "evidence"])
        writer.writeheader()
        for row in instances.get("relationships") or []:
            writer.writerow(
                {
                    "type": row.get("type", ""),
                    "from": json.dumps(row.get("from") or {}, ensure_ascii=False),
                    "to": json.dumps(row.get("to") or {}, ensure_ascii=False),
                    "properties": json.dumps(row.get("properties") or {}, ensure_ascii=False),
                    "evidence": json.dumps(row.get("evidence") or [], ensure_ascii=False),
                }
            )


def extract_from_sources(tenant_id: str, ontology: dict, source_paths: list[Path]) -> tuple[dict, dict]:
    llm_settings()
    sources = source_map(source_paths, tenant_id)
    parts: list[dict] = []
    for path in source_paths:
        text = sources[str(path)]
        parts.append(seed_instances(tenant_id, ontology, path, text))
        for chunk in chunk_text(text):
            parts.append(extract_chunk(ontology, path.name, chunk))
    merged = merge_extractions(parts)
    prepared = {
        "tenant_id": tenant_id,
        "ontology_version": ontology.get("ontology_version"),
        "entities": [fill_id_keys(row, ontology) for row in merged.get("entities") or []],
        "relationships": list(merged.get("relationships") or []),
    }
    kept, quote_issues = drop_bad_quotes(prepared, sources)
    issues = quote_issues + validate_instances(kept, ontology)
    return kept, report(issues)
