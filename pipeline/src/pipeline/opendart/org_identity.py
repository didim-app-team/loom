"""Organization 키 통일 (H4-2): 서식마다 다른 ``ext_id`` 종류를 회사개황으로 ``corp_code``에 맞춘다.

우선순위 ``jurir_no`` → ``bizr_no`` → 키 자체 → 정규화 이름. 한 ``corp_code``로만 풀릴 때만 치환하고,
이름이 둘 이상을 가리키거나 모르면 그대로 둔다(ER 보류·모델 보조 대상).
"""

from __future__ import annotations

import argparse
import copy
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

from pipeline.opendart.doc_mapping import normalize_org_name

_CORP_CODE = re.compile(r"^\d{8}$")
_JURIR = re.compile(r"^\d{13}$")
_TYPED_BIZR = re.compile(r"^[A-Z]:(\d{3})-?(\d{2})-?(\d{5})$")
_BIZR = re.compile(r"^(\d{3})-?(\d{2})-?(\d{5})$")
_BIRTHLESS_PERSON = re.compile(r"^(\d{8}):(.+):$")
_HANGUL = re.compile(r"[가-힣]")
_LATIN_RUN = re.compile(r"(?<![a-z])[a-z]{1,4}(?![a-z])")
_LETTER_NAMES = dict(zip(
    "abcdefghijklmnopqrstuvwxyz",
    "에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 엑스 와이 제트".split(),
))


def latin_reading(norm: str) -> str:
    """Spell 1–4 letter Latin runs of a normalized name as Korean letter names (``sk온`` → ``에스케이온``)."""
    return _LATIN_RUN.sub(lambda m: "".join(_LETTER_NAMES[c] for c in m.group()), norm)


def _digits(match: re.Match[str] | None) -> str | None:
    return "".join(match.groups()) if match else None


class OrgIdentityIndex:
    def __init__(self) -> None:
        self.corp_codes: set[str] = set()
        self._jurir: dict[str, set[str]] = defaultdict(set)
        self._bizr: dict[str, set[str]] = defaultdict(set)
        self._name: dict[str, set[str]] = defaultdict(set)
        self._known_org: dict[str, set[str]] = defaultdict(set)
        self._known_ids: set[str] = set()
        self._known_person: dict[tuple[str, str], set[str]] = defaultdict(set)
        self._readings: dict[int, dict[str, set[str]]] = {}
        self.master_ids: dict[str, dict[str, str]] = {}
        self._known_bizr: dict[str, set[str]] = defaultdict(set)

    def add_known(self, entities: Iterable[tuple[str, str, str | None]]) -> None:
        """Graph keys already loaded: identifier-keyed Organizations by name, birth-keyed Persons by (corp_code, name)."""
        self._readings.clear()
        for label, ext_id, name in entities:
            if label == "Organization" and (_CORP_CODE.fullmatch(ext_id) or _JURIR.fullmatch(ext_id) or _TYPED_BIZR.fullmatch(ext_id)):
                norm = normalize_org_name(str(name or ""))
                if norm:
                    self._known_org[norm].add(ext_id)
                self._known_ids.add(ext_id)
                bizr = _digits(_TYPED_BIZR.fullmatch(ext_id))
                if bizr:
                    self._known_bizr[bizr].add(ext_id)
            elif label == "Person":
                corp, _, rest = ext_id.partition(":")
                person, _, birth = rest.rpartition(":")
                norm = normalize_org_name(person)
                if _CORP_CODE.fullmatch(corp) and birth and norm:
                    self._known_person[(corp, norm)].add(ext_id)

    def resolve_person(self, ext_id: str) -> str:
        m = _BIRTHLESS_PERSON.fullmatch(ext_id)
        found = self._known_person.get((m.group(1), normalize_org_name(m.group(2)) or "")) if m else None
        if not found or len({k.rpartition(":")[2] for k in found}) != 1:
            return ext_id
        return min(found, key=lambda k: (" " in k, k))

    @classmethod
    def from_companies(cls, companies: Iterable[Mapping[str, Any]]) -> OrgIdentityIndex:
        idx = cls()
        for c in companies:
            code = str(c.get("corp_code") or "")
            if not _CORP_CODE.fullmatch(code):
                continue
            idx.corp_codes.add(code)
            ids = idx.master_ids.setdefault(code, {})
            if _JURIR.fullmatch(str(c.get("jurir_no") or "")):
                idx._jurir[str(c["jurir_no"])].add(code)
                ids["jurir_no"] = str(c["jurir_no"])
            bizr = _digits(_BIZR.fullmatch(str(c.get("bizr_no") or "")))
            if bizr:
                idx._bizr[bizr].add(code)
                ids["bizr_no"] = bizr
            for field in ("corp_name", "stock_name"):
                name = normalize_org_name(str(c.get(field) or ""))
                if name:
                    idx._name[name].add(code)
        return idx

    @classmethod
    def from_company_dir(cls, directory: Path) -> OrgIdentityIndex:
        def rows() -> Iterable[Mapping[str, Any]]:
            for path in sorted(directory.glob("*.json")):
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("status") == "000":
                    yield data

        return cls.from_companies(rows())

    def resolve(self, ext_id: str, props: Mapping[str, Any] | None = None) -> tuple[str, str]:
        """(canonical ext_id, status) — status: resolved | unchanged | ambiguous | unknown."""
        props = props or {}
        bizr_prop = _digits(_BIZR.fullmatch(str(props.get("bizr_no") or "")))
        steps: list[tuple[dict[str, set[str]], str | None]] = [
            (self._jurir, str(props.get("jurir_no") or "")),
            (self._bizr, bizr_prop),
            (self._jurir, ext_id if _JURIR.fullmatch(ext_id) else None),
            (self._bizr, _digits(_TYPED_BIZR.fullmatch(ext_id))),
        ]
        for table, key in steps:
            found = table.get(key) if key else None
            if found and len(found) == 1:
                code = next(iter(found))
                return code, "unchanged" if code == ext_id else "resolved"
        if _CORP_CODE.fullmatch(ext_id) and ext_id in self.corp_codes:
            return ext_id, "unchanged"
        same_bizr = self._known_bizr.get(_digits(_TYPED_BIZR.fullmatch(ext_id)) or "")
        if same_bizr and len(same_bizr) == 1:
            key = next(iter(same_bizr))
            return key, "unchanged" if key == ext_id else "resolved"
        if _JURIR.fullmatch(ext_id) or _TYPED_BIZR.fullmatch(ext_id) or _CORP_CODE.fullmatch(ext_id):
            return ext_id, "unknown"
        norm = normalize_org_name(ext_id) or ""
        found = self._resolve_name(ext_id, norm, self._name, self._known_org)
        if found[1] == "unknown" and _HANGUL.search(norm):
            found = self._resolve_name(ext_id, latin_reading(norm), self._reading(self._name), self._reading(self._known_org))
        return found

    def _resolve_name(
        self, ext_id: str, key: str, names: Mapping[str, set[str]], known_names: Mapping[str, set[str]]
    ) -> tuple[str, str]:
        by_name = names.get(key)
        if by_name:
            in_graph = by_name & self._known_ids
            if len(by_name) == 1 or len(in_graph) == 1:
                return next(iter(by_name if len(by_name) == 1 else in_graph)), "resolved"
            return ext_id, "ambiguous"
        known = known_names.get(key)
        if known:
            return (next(iter(known)), "resolved") if len(known) == 1 else (ext_id, "ambiguous")
        return ext_id, "unknown"

    def _reading(self, names: dict[str, set[str]]) -> dict[str, set[str]]:
        if id(names) not in self._readings:
            index: dict[str, set[str]] = defaultdict(set)
            for name, codes in names.items():
                index[latin_reading(name)] |= codes
            self._readings[id(names)] = index
        return self._readings[id(names)]


def normalize_person_key(ext_id: str) -> str:
    """``corp_code:이름:생년월`` — name segment normalized (spaces·footnote marks dropped)."""
    corp, sep, rest = ext_id.partition(":")
    name, sep2, birth = rest.rpartition(":")
    if not (sep and sep2):
        return ext_id
    return f"{corp}:{normalize_org_name(name) or name}:{birth}"


def person_rows(rows: Iterable[Mapping[str, Any]]) -> Iterator[tuple[str, str, str | None]]:
    """(``Person``, normalized ext_id, name) of Person entity rows — for ``add_known``."""
    for row in rows:
        f = row.get("fields") or {}
        if f.get("type") == "Person" and f.get("ext_id"):
            yield "Person", normalize_person_key(str(f["ext_id"])), f.get("name")


def canonicalize_rows(
    rows: Sequence[Mapping[str, Any]], index: OrgIdentityIndex
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Rewrite Organization ``ext_id`` and relationship endpoints. Stats count entity rows only."""
    out = [copy.deepcopy(dict(r)) for r in rows]
    stats = {"resolved": 0, "unchanged": 0, "ambiguous": 0, "unknown": 0, "person_resolved": 0}
    cache: dict[str, str] = {}
    index.add_known(person_rows(out))

    def person(ext_id: str) -> str:
        return normalize_person_key(index.resolve_person(normalize_person_key(ext_id)))

    for row in out:
        f = row.get("fields") or {}
        if f.get("type") == "Organization" and f.get("ext_id"):
            new, status = index.resolve(str(f["ext_id"]), f)
            stats[status] += 1
            cache[str(f["ext_id"])] = new
            f["ext_id"] = new
            for prop, value in index.master_ids.get(new, {}).items():
                f.setdefault(prop, value)
        elif f.get("type") == "Person" and f.get("ext_id"):
            new = person(str(f["ext_id"]))
            stats["person_resolved"] += new != normalize_person_key(str(f["ext_id"]))
            f["ext_id"] = new
            corp = new.partition(":")[0]
            if _CORP_CODE.fullmatch(corp):
                f.setdefault("corp_code", corp)
    for row in out:
        f = row.get("fields") or {}
        if not f.get("rel_type"):
            continue
        for end in ("from", "to"):
            if f.get(f"{end}_type") == "Organization":
                old = str(f[f"{end}_keys"]["ext_id"])
                new = cache.get(old) or index.resolve(old)[0]
                f[f"{end}_keys"] = {**f[f"{end}_keys"], "ext_id": new}
            elif f.get(f"{end}_type") == "Person":
                f[f"{end}_keys"] = {**f[f"{end}_keys"], "ext_id": person(str(f[f"{end}_keys"]["ext_id"]))}
    return out, stats


def load_known(query: Callable[[str], list[list[Any]]], *, page: int = 2000) -> Iterator[tuple[str, str, str | None]]:
    """(label, ext_id, name) of Organization·Person nodes in the graph, paged by ext_id."""
    for label in ("Organization", "Person"):
        skip = 0
        while rows := query(f"MATCH (n:{label}) RETURN n.ext_id, n.name ORDER BY n.ext_id SKIP {skip} LIMIT {page}"):
            for ext_id, name in rows:
                if ext_id:
                    yield label, str(ext_id), name
            skip += len(rows)


def main(argv: Sequence[str] | None = None) -> int:
    import os

    ap = argparse.ArgumentParser(description="Organization ext_id → corp_code (ingest JSONL in/out)")
    ap.add_argument("--ingest", type=Path, required=True)
    ap.add_argument("--company-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--known-from-hydra", help="Hydra URL — 그래프 기존 키 참조(H4-4), 토큰은 HYDRA_AUTH_TOKEN")
    ap.add_argument("--known-ingest", type=Path, action="append", default=[], help="다른 ingest JSONL의 Person 키 참조(H4-6, 반복 가능)")
    args = ap.parse_args(argv)

    def read(path: Path) -> list[dict[str, Any]]:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    rows = read(args.ingest)
    index = OrgIdentityIndex.from_company_dir(args.company_dir)
    for path in args.known_ingest:
        index.add_known(person_rows(read(path)))
    if args.known_from_hydra:
        from pipeline.hydra_client import HydraClient, decode_rows

        client = HydraClient(args.known_from_hydra, token=os.environ.get("HYDRA_AUTH_TOKEN"))
        index.add_known(load_known(lambda cypher: decode_rows(client.query(cypher, {}))))
    out, stats = canonicalize_rows(rows, index)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
