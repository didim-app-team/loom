"""ER 모델 보조 (H4-3): 같은 이름·다른 ``id_keys`` 쌍을 모델이 판정해 검수 큐에 근거와 함께 올린다.

판정은 제안일 뿐이다 — 그래프·ER 결과를 바꾸지 않고 자동 병합하지 않는다 (ARCHITECTURE §5.4, pipeline/DESIGN).
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import itertools
import json
import os
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from compiler.id_keys import entity_physical_id
from compiler.load import load_catalog, load_ontology

Chat = Callable[..., Mapping[str, Any]]

_META = frozenset({"type", "rel_type", "from_type", "to_type", "from_keys", "to_keys"})
_CONTEXT_LINES = 6

_SYSTEM = (
    "두 개체가 같은 실체(같은 법인·같은 사람)인지 판정한다. "
    "오직 입력에 주어진 이름·식별자·맥락만 근거로 삼으며, 입력에 없는 사명 변경·리브랜딩·인수·합병·계열 관계 같은 외부 지식을 추측하거나 지어내지 않는다. "
    "표기 차이(법인 형태, 국가·지역 수식어, 띄어쓰기, 영문 약자의 한글 음차)만으로 핵심 고유명사가 같을 때만 같을 수 있다. "
    "핵심 고유명사가 다르거나 동명이인·별개 법인/펀드이거나 맥락(식별자·소속·직위·관계)이 서로 어긋나면 다르다(same=false). "
    "기본은 다르다고 보되 입력만으로 분명히 같을 때만 same=true, 확신이 낮으면 confidence=low. reason은 한국어로 쓴다. JSON으로만 답한다."
)
_FORMAT = {
    "type": "object",
    "required": ["same", "confidence", "reason"],
    "properties": {"same": {"type": "boolean"}, "confidence": {"type": "string", "enum": ["high", "low"]}, "reason": {"type": "string"}},
}


def _name_key(value: Any) -> str | None:
    text = str(value or "").strip().casefold()
    return text or None


def _distinct(label: str, a: Mapping[str, Any], b: Mapping[str, Any], schema: Mapping[str, Any]) -> bool:
    hints = ((schema.get("entities") or {}).get(label) or {}).get("extract_hints") or {}
    for attr in hints.get("er_distinct_by") or ():
        x, y = a.get(attr), b.get(attr)
        if x not in (None, "") and y not in (None, "") and str(x) != str(y):
            return True
    return False


def _context(label: str, ext_id: str, props: Mapping[str, Any], edges: Sequence[tuple[str, Mapping[str, Any]]], names: Mapping[tuple[str, str], str]) -> list[str]:
    shown = ", ".join(f"{k}={v}" for k, v in props.items() if v not in (None, ""))
    lines = [shown]
    for here, e in edges:
        there = "to" if here == "from" else "from"
        other_type, other_id = e.get(f"{there}_type"), (e.get(f"{there}_keys") or {}).get("ext_id")
        other = names.get((str(other_type), str(other_id)), str(other_id))
        extra = ", ".join(f"{k}={v}" for k, v in e.items() if k not in _META and v not in (None, ""))
        arrow = "→" if here == "from" else "←"
        lines.append(f"{e['rel_type']} {arrow} {other} ({other_type}{'; ' + extra if extra else ''})")
    return list(dict.fromkeys(lines))[:_CONTEXT_LINES]


def candidate_pairs(rows: Sequence[Mapping[str, Any]], schema: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Same label + same name (casefold) + different ext_id, minus ``er_distinct_by`` differences."""
    props: dict[tuple[str, str], dict[str, Any]] = {}
    edges: dict[tuple[str, str], list[tuple[str, Mapping[str, Any]]]] = defaultdict(list)
    for row in rows:
        f = row.get("fields") or {}
        if f.get("rel_type"):
            for end in ("from", "to"):
                edges[(str(f.get(f"{end}_type")), str((f.get(f"{end}_keys") or {}).get("ext_id")))].append((end, f))
        elif f.get("type") and f.get("ext_id"):
            merged = props.setdefault((str(f["type"]), str(f["ext_id"])), {})
            for k, v in f.items():
                if k != "type" and v not in (None, "") and k not in merged:
                    merged[k] = v
    names = {key: str(p.get("name") or "") or key[1] for key, p in props.items()}
    by_name: dict[tuple[str, str], list[str]] = defaultdict(list)
    for (label, ext_id), p in props.items():
        if (((schema.get("entities") or {}).get(label) or {}).get("extract_hints") or {}).get("er_name_match") is False:
            continue
        key = _name_key(p.get("name"))
        if key:
            by_name[(label, key)].append(ext_id)
    out: list[dict[str, Any]] = []
    for (label, _), ids in sorted(by_name.items()):
        for x, y in itertools.combinations(sorted(ids), 2):
            if _distinct(label, props[(label, x)], props[(label, y)], schema):
                continue
            out.append(
                {
                    "label": label,
                    "a": {"ext_id": x, "context": _context(label, x, props[(label, x)], edges[(label, x)], names)},
                    "b": {"ext_id": y, "context": _context(label, y, props[(label, y)], edges[(label, y)], names)},
                }
            )
    return out


def judge_pair(pair: Mapping[str, Any], chat: Chat, *, schema: Mapping[str, Any] | None = None) -> dict[str, Any]:
    def side(tag: str) -> str:
        s = pair[tag]
        return f"{tag.upper()} ({s['ext_id']}):\n" + "\n".join(f"- {line}" for line in s["context"])

    user = f"유형: {pair['label']}\n{side('a')}\n{side('b')}"
    hint = (((schema or {}).get("entities") or {}).get(pair["label"]) or {}).get("extract_hints", {}).get("er_judge_hint")
    system = f"{_SYSTEM} {hint}" if hint else _SYSTEM
    try:
        r = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], _FORMAT)
        d = json.loads(r["content"])
        reason = str(d.get("reason", ""))
        if bool(d["same"]):
            return {"decision": "same" if d.get("confidence") == "high" else "unsure", "confidence": d.get("confidence"), "reason": reason}
        return {"decision": "different", "confidence": d.get("confidence"), "reason": reason}
    except Exception:  # 판정 실패는 같다고 보지 않는다
        return {"decision": "unsure", "confidence": None, "reason": "judge-error"}


def assist(rows: Sequence[Mapping[str, Any]], schema: Mapping[str, Any], chat: Chat, *, model: str, limit: int | None = None) -> list[dict[str, Any]]:
    pairs = candidate_pairs(rows, schema)
    return [{**p, "verdict": judge_pair(p, chat, schema=schema), "model": model} for p in (pairs[:limit] if limit else pairs)]


def _hydra_node_context(
    hydra_client: Any,
    *,
    store_id: str,
    label: str,
    matched_ext_id: str,
    schema: Mapping[str, Any],
) -> list[str]:
    from pipeline.hydra_client import decode_rows

    if hydra_client is None or not matched_ext_id:
        return [f"ext_id={matched_ext_id}"]
    spec = ((schema.get("entities") or {}).get(label)) or {}
    id_keys = tuple(spec.get("id_keys") or ("ext_id",))
    props_decl = spec.get("properties") or {}
    cols = list(props_decl.keys()) if isinstance(props_decl, Mapping) and props_decl else list(id_keys)
    pid = entity_physical_id(store_id, label, id_keys, {id_keys[0]: matched_ext_id})
    lines: list[str] = []
    try:
        ret = ", ".join(f"n.{c}" for c in cols)
        raw = hydra_client.query(
            f"MATCH (n:{label} {{id: $pid}}) RETURN {ret} LIMIT 1",
            {"pid": pid},
        )
        rows = decode_rows(raw)
        if rows:
            shown = ", ".join(f"{c}={v}" for c, v in zip(cols, rows[0]) if v not in (None, ""))
            if shown:
                lines.append(shown)
        edge_raw = hydra_client.query(
            f"MATCH (n:{label} {{id: $pid}}) OPTIONAL MATCH (n)-[r]-(m) "
            "RETURN type(r) AS rel, CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS dir, coalesce(m.name, m.ext_id) AS other_name LIMIT 5",
            {"pid": pid},
        )
        for erow in decode_rows(edge_raw):
            if erow and erow[0]:
                arrow = "→" if erow[1] == "out" else "←"
                lines.append(f"{erow[0]} {arrow} {erow[2] or ''}".strip())
    except Exception:
        pass
    return lines[:_CONTEXT_LINES] or [f"ext_id={matched_ext_id}"]


def assist_loom_er_pending(
    conn_or_dsn: Any,
    *,
    store_id: str,
    schema: Mapping[str, Any],
    chat: Chat,
    model: str,
    hydra_client: Any = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """Attach ``llm_assist`` verdicts to ``loom.er_pending.candidate_scores`` without promoting."""

    def _open() -> Any:
        if not isinstance(conn_or_dsn, str):
            return nullcontext(conn_or_dsn)
        import time

        import psycopg

        for attempt in range(3):
            try:
                return psycopg.connect(conn_or_dsn)
            except psycopg.OperationalError:
                if attempt == 2:
                    raise
                time.sleep(1.0)

    with _open() as conn:
        rows = conn.execute(
            "SELECT e.id, n.label, n.name, n.id_keys, e.candidate_scores "
            "FROM loom.er_pending e JOIN loom.nodes n USING (store_id, id) "
            "WHERE e.store_id = %s ORDER BY e.id",
            (store_id,),
        ).fetchall()

    counts: dict[str, int] = defaultdict(int)
    counts["total"] = len(rows)
    counts["judged"] = 0
    counts["skipped"] = 0

    for entity_id, label, name, id_keys_raw, scores_raw in (rows[:limit] if limit else rows):
        id_keys = json.loads(id_keys_raw) if isinstance(id_keys_raw, str) else dict(id_keys_raw or {})
        scores = json.loads(scores_raw) if isinstance(scores_raw, str) else list(scores_raw or [])
        if not scores:
            counts["skipped"] += 1
            continue
        first = dict(scores[0])
        if not force and isinstance(first.get("llm_assist"), Mapping):
            counts["skipped"] += 1
            continue
        matched_id = str(first.get("matched_id") or "")
        _, _, matched_ext_id = matched_id.partition(":")
        matched_ext_id = matched_ext_id.replace("|", ":") if label == "Person" else matched_ext_id
        a_ext_id = str(next(iter(id_keys.values()), entity_id))
        a_ctx = [", ".join(f"{k}={v}" for k, v in {**id_keys, "name": name}.items() if v not in (None, ""))]
        b_ctx = _hydra_node_context(
            hydra_client,
            store_id=store_id,
            label=str(label),
            matched_ext_id=matched_ext_id,
            schema=schema,
        )
        pair = {
            "label": str(label),
            "a": {"ext_id": a_ext_id, "context": a_ctx},
            "b": {"ext_id": matched_ext_id or matched_id, "context": b_ctx},
        }
        verdict = judge_pair(pair, chat, schema=schema)
        first["llm_assist"] = {**verdict, "model": model}
        scores[0] = first
        with _open() as conn:
            conn.execute(
                "UPDATE loom.er_pending SET candidate_scores = %s::jsonb WHERE store_id = %s AND id = %s",
                (json.dumps(scores, ensure_ascii=False), store_id, entity_id),
            )
            if hasattr(conn, "commit"):
                conn.commit()
        counts["judged"] += 1
        counts[verdict["decision"]] += 1

    return dict(counts)


def ollama_chat(host: str, model: str, timeout: int = 300, num_predict: int = 300) -> Chat:
    def chat(messages: list[dict[str, str]], fmt: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        body: dict[str, Any] = {"model": model, "stream": False, "think": False, "options": {"temperature": 0, "num_predict": num_predict}, "messages": messages}
        if fmt:
            body["format"] = fmt
        req = urllib.request.Request(f"{host}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        return {"content": json.load(urllib.request.urlopen(req, timeout=timeout))["message"]["content"]}

    return chat


def main(argv: Sequence[str] | None = None) -> int:
    from compiler.compile import compile_artifacts
    from pipeline.hydra_client import HydraClient

    ap = argparse.ArgumentParser(description="ER 모델 보조: 같은 이름·다른 키 쌍 판정 → er_review.jsonl 또는 live loom.er_pending (그래프 불변)")
    ap.add_argument("--ingest", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--loom-dsn", default=os.environ.get("LOOM_PG_DSN", ""))
    ap.add_argument("--hydra-url", default=os.environ.get("HYDRA_URL", ""))
    ap.add_argument("--token-env", default="HYDRA_AUTH_TOKEN")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--tenant-id", default="dart")
    ap.add_argument("--store-id", default="hydra")
    ap.add_argument("--model", required=True)
    ap.add_argument("--host", default="http://localhost:11434")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args(argv)
    root = Path("tenants") / args.tenant_id
    artifacts = compile_artifacts(load_ontology(root / "ontology.yaml"), load_catalog(root / "stores" / args.store_id / "catalog.yaml"))
    chat = ollama_chat(args.host, args.model)

    if args.loom_dsn and args.ingest is None:
        hclient = HydraClient(args.hydra_url, token=os.environ.get(args.token_env, "")) if args.hydra_url else None
        summary = assist_loom_er_pending(
            args.loom_dsn,
            store_id=args.store_id,
            schema=artifacts["extract_schema"],
            chat=chat,
            model=args.model,
            hydra_client=hclient,
            limit=args.limit,
            force=args.force,
        )
        print(json.dumps(summary, ensure_ascii=False))
        return 0

    if args.ingest is None or args.out is None:
        ap.error("--ingest and --out are required unless --loom-dsn is given")
    rows = [json.loads(line) for line in args.ingest.read_text(encoding="utf-8").splitlines() if line.strip()]
    records = assist(rows, artifacts["extract_schema"], chat, model=args.model, limit=args.limit)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    counts: dict[str, int] = defaultdict(int)
    for r in records:
        counts[r["verdict"]["decision"]] += 1
    print(json.dumps({"pairs": len(records), **counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
