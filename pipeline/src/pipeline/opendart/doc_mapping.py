"""Hydra ``mappings.documents`` interpreter: DART filing XML cells → ingest rows.

Shape: ARCHITECTURE §3. Rows use the rule-extract ``fields`` contract
(``type`` for nodes, ``rel_type``/``from_*``/``to_*`` for edges).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Mapping

_REF = re.compile(r"\$\{([^}]*)\}")
_SPACE = re.compile(r"\s+")
_NULLS = ("", "-")


@dataclass
class Filing:
    acode: str
    corp_code: str
    _rows: list[dict[str, tuple[str, str]]] = field(default_factory=list)

    def first(self, code: str) -> tuple[str, str] | None:
        for cells in self._rows:
            if code in cells:
                return cells[code]
        return None

    def rows(self, anchor: str) -> list[dict[str, tuple[str, str]]]:
        return [cells for cells in self._rows if anchor in cells]


def _cell_text(el: ET.Element) -> str:
    return _SPACE.sub(" ", "".join(el.itertext())).strip()


_BARE_AMP = re.compile(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)")
_BARE_LT = re.compile(r"<(?=[^A-Za-z/?!])")


def parse_filing(xml: str) -> Filing:
    """Parse filing XML (bare ``&`` and non-tag ``<`` escaped first). Raises ``ET.ParseError`` if still malformed."""
    sanitized = _BARE_LT.sub("&lt;", _BARE_AMP.sub("&amp;", xml))
    root = ET.fromstring(sanitized.encode("utf-8"))
    name = root.find(".//DOCUMENT-NAME")
    company = root.find(".//COMPANY-NAME")
    filing = Filing(
        acode=(name.get("ACODE") or "") if name is not None else "",
        corp_code=(company.get("AREGCIK") or "") if company is not None else "",
    )
    for tr in root.iter("TR"):
        cells: dict[str, tuple[str, str]] = {}
        for el in tr.iter():
            if el.tag == "TE" and el.get("ACODE"):
                text = _cell_text(el)
                cells.setdefault(el.get("ACODE", ""), (text, text))
            elif el.tag == "TU" and el.get("AUNIT"):
                text = _cell_text(el)
                cells.setdefault(el.get("AUNIT", ""), (el.get("AUNITVALUE") or text, text))
        if cells:
            filing._rows.append(cells)
    return filing


def coerce_value(value: Any, type_name: str | None) -> Any:
    """Cast to the ontology property type; unparsable → None."""
    if value is None:
        return None
    if type_name == "float":
        try:
            return float(str(value).replace(",", ""))
        except ValueError:
            return None
    if type_name == "bool":
        if isinstance(value, bool):
            return value
        low = str(value).strip().lower()
        if low in ("y", "true", "1"):
            return True
        if low in ("n", "false", "0"):
            return False
        return None
    return value if isinstance(value, bool) else str(value)


_YYYYMM = re.compile(r"^(?:19|20)\d{2}(?:0[1-9]|1[0-2])$")
_YYMMDD = re.compile(r"^(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")
_BIZR = re.compile(r"^(\d{3})-?(\d{2})-?(\d{5})$")


def _to_birth_ym(text: str) -> str | None:
    if _YYYYMM.fullmatch(text):
        return text
    m = _YYMMDD.fullmatch(text)
    if not m:
        return None
    yy, mm, _ = m.groups()
    century = "20" if int(yy) < 20 else "19"
    return f"{century}{yy}{mm}"


def _to_bizr(text: str) -> str | None:
    m = _BIZR.fullmatch(text)
    return "".join(m.groups()) if m else None


def _lookup(ref: str, doc: Mapping[str, Any], filing: Filing, cells: Mapping[str, tuple[str, str]] | None) -> Any:
    kind, _, name = ref.partition(".")
    if kind == "doc":
        return doc.get(name)
    pair = (cells or {}).get(name) or filing.first(name)
    if pair is None:
        return None
    text = pair[1] if kind == "text" else pair[0]
    if text in _NULLS:
        return None
    if kind == "ym":
        return _to_birth_ym(text)
    if kind == "bizr":
        return _to_bizr(text)
    return text


def _matches_when(
    when: Mapping[str, Any] | None,
    filing: Filing,
    cells: Mapping[str, tuple[str, str]] | None,
) -> bool:
    if not when:
        return True
    for code, expected in when.items():
        pair = (cells or {}).get(code) or filing.first(code)
        if pair is None:
            return False
        allowed = {expected} if isinstance(expected, str) else set(expected)
        if pair[0] not in allowed:
            return False
    return True


def _resolve(value: Any, doc: Mapping[str, Any], filing: Filing, cells: Mapping[str, tuple[str, str]] | None) -> Any:
    if not isinstance(value, str) or "${" not in value:
        return value
    lone = _REF.fullmatch(value)
    if lone:
        return _lookup(lone.group(1), doc, filing, cells)
    parts: list[str] = []
    for ref in _REF.findall(value):
        got = _lookup(ref, doc, filing, cells)
        if got is None:
            return None
        parts.append(str(got))
    pieces = iter(parts)
    return _REF.sub(lambda _m: next(pieces), value)


def _prop_types(schema: Mapping[str, Any], kind: str, name: str) -> Mapping[str, str]:
    return (schema.get(kind) or {}).get(name, {}).get("properties") or {}


def apply_document_mapping(
    spec: Mapping[str, Any],
    filing: Filing,
    list_row: Mapping[str, str],
    *,
    schema: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """One filing → ingest rows. Null id keys skip the item; null properties are dropped."""
    rcept_no = str(list_row.get("rcept_no") or "")
    report_nm = str(list_row.get("report_nm") or "")
    doc = {
        "rcept_no": rcept_no,
        "rcept_dt": str(list_row.get("rcept_dt") or ""),
        "corp_code": filing.corp_code or str(list_row.get("corp_code") or ""),
        "corp_name": str(list_row["corp_name"]) if list_row.get("corp_name") else None,
        "report_nm": report_nm,
        "is_correction": "정정" in report_nm,
    }
    title = str(spec.get("title") or "")
    out: list[dict[str, Any]] = []
    doc_nodes: dict[str, tuple[str, dict[str, Any]]] = {}
    row_nodes_by_row: dict[int, dict[str, tuple[str, dict[str, Any]]]] = {}

    for idx, item in enumerate(spec.get("emit") or []):
        each = item.get("each")
        scopes: list[tuple[str, int, Mapping[str, tuple[str, str]] | None]] = (
            [(f"{idx}", -1, None)]
            if each is None
            else [(f"{idx}:{n}", n, cells) for n, cells in enumerate(filing.rows(each))]
        )
        for suffix, n, cells in scopes:
            if not _matches_when(item.get("when"), filing, cells):
                continue
            row_nodes = row_nodes_by_row.setdefault(n, {})
            entity = item.get("entity")
            if entity is not None:
                types = _prop_types(schema, "entities", entity)
                props = {
                    k: coerce_value(_resolve(v, doc, filing, cells), types.get(k))
                    for k, v in (item.get("set") or {}).items()
                }
                id_keys = (schema["entities"][entity].get("id_keys")) or []
                if any(props.get(k) is None for k in id_keys):
                    continue
                if item.get("as"):
                    (doc_nodes if each is None else row_nodes)[item["as"]] = (
                        entity,
                        {k: props[k] for k in id_keys},
                    )
                fields: dict[str, Any] = {"type": entity}
                fields.update({k: v for k, v in props.items() if v is not None})
            else:
                rel = item["relationship"]
                ends = []
                for end in ("from", "to"):
                    node = row_nodes.get(item[end]) or doc_nodes.get(item[end])
                    ends.append(node)
                if any(n is None for n in ends):
                    continue
                types = _prop_types(schema, "relationships", rel)
                props = {
                    k: coerce_value(_resolve(v, doc, filing, cells), types.get(k))
                    for k, v in (item.get("set") or {}).items()
                }
                fields = {
                    "rel_type": rel,
                    "from_type": ends[0][0],
                    "to_type": ends[1][0],
                    "from_keys": ends[0][1],
                    "to_keys": ends[1][1],
                }
                fields.update({k: v for k, v in props.items() if v is not None})
            out.append(
                {
                    "source_id": f"opendart:docmap:{rcept_no}:{suffix}",
                    "text": f"{title} {rcept_no}".strip(),
                    "fields": fields,
                }
            )
    return out
