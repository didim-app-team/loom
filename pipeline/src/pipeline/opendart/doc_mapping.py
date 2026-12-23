"""Hydra ``mappings.documents`` interpreter: DART filing XML cells → ingest rows.

Shape: ARCHITECTURE §3. Rows use the rule-extract ``fields`` contract
(``type`` for nodes, ``rel_type``/``from_*``/``to_*`` for edges).
"""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Mapping, Sequence

_REF = re.compile(r"\$\{([^}]*)\}")
_SPACE = re.compile(r"\s+")
_NULLS = ("", "-")


@dataclass
class Filing:
    acode: str
    corp_code: str
    _rows: list[dict[str, tuple[str, str]]] = field(default_factory=list)
    _root: ET.Element | None = None
    form_name: str = ""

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
# 본문에 `<NICE 신용평가 정의>`·`<III. 재무에 관한 사항>` 같은 꺾쇠 텍스트가 있다 → 태그 모양이 아니면 escape
_BARE_LT = re.compile(
    r"<(?!/?[A-Za-z][\w.:-]*(?:\s+[A-Za-z_:][\w.:-]*\s*=\s*\"[^\"<]*\")*\s*/?>|[?!])"
)
# 영문 번역 속성 ENG 값에 이스케이프 안 된 `"`가 섞인다 → 다음 속성·태그 끝 앞의 `"`까지를 값으로 보고 속성째 버린다
_ENG_ATTR = re.compile(r'\s+ENG="(?:[^"<>]|"(?!\s+[A-Za-z_:][\w.:-]*\s*=|\s*/?>))*"(?=\s+[A-Za-z_:][\w.:-]*\s*=|\s*/?>)')


def parse_filing(xml: str) -> Filing:
    """Parse filing XML (ENG attrs dropped, bare ``&`` and non-tag ``<`` escaped first). Raises ``ET.ParseError`` if still malformed."""
    sanitized = _BARE_LT.sub("&lt;", _BARE_AMP.sub("&amp;", _ENG_ATTR.sub("", xml)))
    root = ET.fromstring(sanitized.encode("utf-8"))
    name = root.find(".//DOCUMENT-NAME")
    company = root.find(".//COMPANY-NAME")
    filing = Filing(
        acode=(name.get("ACODE") or "") if name is not None else "",
        corp_code=(company.get("AREGCIK") or "") if company is not None else "",
        _root=root,
        form_name=_cell_text(name) if name is not None else "",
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
    summary: dict[str, tuple[str, str]] = {}
    for el in root.iter("EXTRACTION"):
        if el.get("ACODE"):
            text = _cell_text(el)
            summary.setdefault(el.get("ACODE", ""), (text, text))
    if summary:
        filing._rows.append(summary)
    return filing


class _HtmlTables(HTMLParser):
    """HTML → ``TABLE/TR/TD/TH`` tree (other tags dropped, text kept; STYLE/SCRIPT skipped)."""

    _KEEP = ("table", "tr", "td", "th")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = ET.Element("DOCUMENT")
        self._stack = [self.root]
        self._skip = 0
        self._title: list[str] | None = None
        self.title = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("style", "script"):
            self._skip += 1
        elif tag == "title":
            self._title = []
        elif tag == "br":
            self.handle_data(" ")
        elif tag in self._KEEP:
            el = ET.SubElement(self._stack[-1], tag.upper(), {k.upper(): v or "" for k, v in attrs if k in ("rowspan", "colspan")})
            self._stack.append(el)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script"):
            self._skip = max(0, self._skip - 1)
        elif tag == "title" and self._title is not None:
            self.title, self._title = "".join(self._title), None
        elif tag in self._KEEP:
            for i in range(len(self._stack) - 1, 0, -1):
                if self._stack[i].tag == tag.upper():
                    del self._stack[i:]
                    break

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._title is not None:
            self._title.append(data)
            return
        el = self._stack[-1]
        if len(el):
            el[-1].tail = (el[-1].tail or "") + data
        else:
            el.text = (el.text or "") + data


def parse_html_filing(html_text: str) -> Filing:
    """Exchange HTML (xforms, no ACODE) → table-only Filing. ``acode``/``form_name`` = ``<title>`` 서식명 (공백 제거)."""
    parser = _HtmlTables()
    parser.feed(html_text)
    parser.close()
    parent = {child: el for el in parser.root.iter() for child in el}
    for tr in list(parser.root.iter("TR")):
        if {"정정전", "정정후"} <= {_key(_cell_text(c)) for c in tr}:
            table = parent.get(tr)
            while table is not None and table.tag != "TABLE":
                table = parent.get(table)
            if table is not None and table in parent:
                parent[table].remove(table)
                del parent[table]
    parts = parser.title.split("/")
    form = _SPACE.sub("", parts[1]) if len(parts) >= 3 else ""
    return Filing(acode=form, corp_code="", _root=parser.root, form_name=form)


def _key(text: str) -> str:
    return _SPACE.sub("", text)


def _grid(trs: list[ET.Element]) -> list[list[str]]:
    """Rows of cell texts with ROWSPAN/COLSPAN expanded."""
    pending: dict[int, tuple[int, str]] = {}  # column -> (rows left, text)
    grid: list[list[str]] = []
    for tr in trs:
        row: list[str] = []

        def fill_pending() -> None:
            while len(row) in pending:
                left, text = pending[len(row)]
                row.append(text)
                if left > 1:
                    pending[len(row) - 1] = (left - 1, text)
                else:
                    del pending[len(row) - 1]

        for cell in tr:
            if cell.tag not in ("TD", "TH", "TE", "TU"):
                continue
            fill_pending()
            text = _cell_text(cell)
            rowspan = int(cell.get("ROWSPAN") or 1)
            for _ in range(int(cell.get("COLSPAN") or 1)):
                if rowspan > 1:
                    pending[len(row)] = (rowspan - 1, text)
                row.append(text)
        fill_pending()
        grid.append(row)
    return grid


_UNIT = re.compile(r"단위\s*:\s*([^)\]\n]+)")
_ENUM = re.compile(r"^(?:\(\d+\)|\d*\.|[가-하]\.|-|※)")


def _label_key(text: str) -> str:
    return _ENUM.sub("", _key(text)).rstrip(":")


def _unit_factor(scope: ET.Element, unit: Mapping[str, Any], local: Sequence[ET.Element] = ()) -> float | None:
    """One distinct ``단위 : X`` in scope (else in ``local`` elements) listed in ``units`` → multiplier, else None."""
    units = {_key(k): v for k, v in (unit.get("units") or {}).items()}
    for parts in ([scope], local):
        seen = {_key(m.group(1)) for el in parts for m in _UNIT.finditer("\n".join(el.itertext()))}
        if len(seen) == 1:
            return units.get(seen.pop())
    return None
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _scaled(text: str, factor: float | None, units: Mapping[str, float] | None = None) -> str:
    raw = re.sub(r"^약", "", re.sub(r"[\s,]", "", text))
    suffix = next((u for u in sorted(units or {}, key=len, reverse=True) if raw.endswith(_key(u))), None)
    if suffix:
        raw, factor = raw[: -len(_key(suffix))], (units or {})[suffix]
    if factor is None or not _NUMBER.fullmatch(raw):
        return ""
    value = float(raw) * factor
    return str(int(value)) if value.is_integer() else str(value)


def _section(root: ET.Element, note: str | None) -> ET.Element | None:
    if not note:
        return root
    for el in root.iter():
        title = el.find("TITLE")
        if title is not None and title.get("AASSOCNOTE") == note:
            return el
    return None


def virtual_rows(spec: Mapping[str, Any], filing: Filing) -> list[dict[str, tuple[str, str]]]:
    """Code-less form (ARCHITECTURE §4 H2): ``labels`` → one document row, ``tables`` → one row per body row."""
    root = filing._root
    if root is None:
        return []
    out: list[dict[str, tuple[str, str]]] = []
    first_value: dict[str, str] = {}
    for tr in root.iter("TR"):
        texts = [_cell_text(c) for c in tr if c.tag in ("TD", "TH", "TE", "TU")]
        for i, text in enumerate(texts[:-1]):
            first_value.setdefault(_label_key(text), texts[i + 1])
    found: dict[str, tuple[str, str]] = {}
    for code, label in (spec.get("labels") or {}).items():
        for alt in label if isinstance(label, list) else [label]:
            if first_value.get(_label_key(alt), "") not in _NULLS:
                found[code] = (first_value[_label_key(alt)],) * 2
                break
    doc_unit = spec.get("amount_unit") or {}
    if doc_unit:
        factor = _unit_factor(root, doc_unit)
        for code in doc_unit.get("codes") or []:
            if code in found:
                found[code] = (_scaled(found[code][0], factor, doc_unit.get("units")),) * 2
    if found:
        out.append(found)

    for table_spec in spec.get("tables") or []:
        scope = _section(root, table_spec.get("section"))
        if scope is None:
            continue
        unit = table_spec.get("amount_unit") or {}
        skip = {_key(s) for s in table_spec.get("skip") or []}
        wanted = [{_key(a) for a in (h if isinstance(h, list) else [h])} for h in table_spec["header"]]

        def has_header(cells: set[str]) -> bool:
            return all(alts & cells for alts in wanted)

        tables = list(scope.iter("TABLE"))
        for t_idx, table in enumerate(tables):
            trs = list(table.iter("TR"))
            heads = [tr for tr in trs if any(c.tag == "TH" for c in tr)]
            if heads:
                head_grid = _grid(heads)
                body_grid = _grid([tr for tr in trs if tr not in heads])
                if not has_header({_key(t) for row in head_grid for t in row}):
                    continue
            else:
                grid = _grid(trs)
                at = next((i for i, row in enumerate(grid) if has_header({_key(t) for t in row})), None)
                if at is None:
                    continue
                head_grid, body_grid = [grid[at]], grid[at + 1 :]
            factor = _unit_factor(scope, unit, tables[max(t_idx - 1, 0) : t_idx + 1]) if unit else None
            until = {_label_key(u) for u in table_spec.get("until") or []}
            end = next((i for i, row in enumerate(body_grid) if any(_label_key(t) in until for t in row)), None)
            body_grid = body_grid if end is None else body_grid[:end]
            positions: dict[str, list[int]] = {}
            for code, refs in table_spec["columns"].items():
                for ref in refs if isinstance(refs, list) else [refs]:
                    name, _, nth = ref.rpartition("#") if re.search(r"#\d+$", ref) else (ref, "", "1")
                    hits = sorted({c for row in head_grid for c, t in enumerate(row) if _key(t) == _key(name)})
                    if len(hits) >= int(nth):
                        positions.setdefault(code, []).append(hits[int(nth) - 1])
            for row in body_grid:
                if any(_key(t) in skip for t in row):
                    continue
                cells: dict[str, tuple[str, str]] = {}
                for code, cols in positions.items():
                    texts = [row[col] if col < len(row) else "" for col in cols]
                    text = next((t for t in texts if t not in _NULLS), texts[0])
                    if code in (unit.get("columns") or []):
                        text = _scaled(text, factor, unit.get("units"))
                    cells[code] = (text, text)
                if cells:
                    out.append(cells)

    transposed = spec.get("transposed") or {}
    if transposed:
        for table in root.iter("TABLE"):
            trs = [
                tr
                for child in table
                for tr in (
                    [child]
                    if child.tag == "TR"
                    else [x for x in child if x.tag == "TR"]
                    if child.tag in ("TBODY", "THEAD", "TFOOT")
                    else []
                )
            ]
            by_src: dict[str, list[tuple[str, str]]] = {}
            for tr in trs:
                for el in tr:
                    if el.tag == "TE" and el.get("ACODE") in transposed.values():
                        text = _cell_text(el)
                        by_src.setdefault(el.get("ACODE", ""), []).append((text, text))
                    elif el.tag == "TU" and el.get("AUNIT") in transposed.values():
                        text = _cell_text(el)
                        by_src.setdefault(el.get("AUNIT", ""), []).append((el.get("AUNITVALUE") or text, text))
            lengths = {len(by_src.get(src, ())) for src in transposed.values()}
            if len(lengths) == 1 and next(iter(lengths)) >= 1:
                width = next(iter(lengths))
                for col in range(width):
                    out.append({vcode: by_src[src][col] for vcode, src in transposed.items()})

    anchors = spec.get("anchors") or {}
    if anchors:
        combined = Filing(filing.acode, filing.corp_code, filing._rows + out, root, filing.form_name)
        bound: dict[str, tuple[str, str]] = {}
        for vcode, rule in anchors.items():
            for row_cells in combined.rows(rule["each"]):
                if _matches_when(rule.get("when"), combined, row_cells) and rule["from"] in row_cells:
                    bound[vcode] = row_cells[rule["from"]]
                    break
        if bound:
            out.insert(0, bound)
    return out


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
_JURIR = re.compile(r"^(\d{6})-?(\d{7})$")
_DATE = re.compile(r"^(\d{4}|'?\d{2})[.\-년](\d{1,2})[.\-월](\d{1,2})[일.]?$")


def to_ymd(text: str) -> str | None:
    m = _DATE.fullmatch(_SPACE.sub("", text))
    if not m:
        return None
    year, month, day = m.groups()
    year = "20" + year.lstrip("'") if len(year.lstrip("'")) == 2 else year
    return f"{year}{int(month):02d}{int(day):02d}"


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


_LEGAL = re.compile(r"주식회사|유한회사|유한책임회사|합자회사|합명회사|\((?:주|유|재|사|합)\)")
_TRAILING_NOTE = re.compile(r"\([^()]*\)$")
_FOOTNOTE = re.compile(r"(?:※\d*|\*+\d*|[주註]\d+\))$")
_OTHERS = re.compile(r"외\d+(?:인|명|개사)$")
_NAME_PUNCT = re.compile(r"[^0-9a-z가-힣]")


def normalize_org_name(text: str) -> str | None:
    """Org key: NFKC (㈜→(주)), legal-form marks, trailing ``(...)`` notes, footnote marks and ``외 N인`` dropped, lowercase, letters/digits only.

    Same base rule as skills/unstructured-ontology-extraction ``er_resolve.normalize_name``.
    """
    t = _LEGAL.sub("", re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)))
    prev = None
    while prev != t:
        prev = t
        for mark in (_FOOTNOTE, _TRAILING_NOTE, _OTHERS):
            t = mark.sub("", t) or t
    return _NAME_PUNCT.sub("", t.lower()) or None


def _lookup(ref: str, doc: Mapping[str, Any], filing: Filing, cells: Mapping[str, tuple[str, str]] | None) -> Any:
    if "|" in ref:
        return next((v for alt in ref.split("|") if (v := _lookup(alt, doc, filing, cells)) is not None), None)
    kind, _, name = ref.partition(".")
    if kind == "doc":
        return doc.get(name)
    if kind == "norm" and name.startswith("doc."):
        got = doc.get(name[4:])
        return normalize_org_name(str(got)) if got not in (None, "") else None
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
    if kind == "norm":
        return normalize_org_name(text)
    if kind == "date":
        return to_ymd(text)
    if kind == "jurir":
        m = _JURIR.fullmatch(text)
        return "".join(m.groups()) if m else None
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
        if expected is None:
            if pair is not None and pair[0] not in _NULLS:
                return False
            continue
        if pair is None:
            return False
        if isinstance(expected, Mapping):
            if pair[0] in _NULLS or bool(re.search(expected.get("re") or expected["not_re"], pair[0])) != ("re" in expected):
                return False
            continue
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
        "acode": filing.acode,
        "form_name": filing.form_name,
    }
    if spec.get("labels") or spec.get("tables") or spec.get("transposed") or spec.get("anchors"):
        filing = Filing(filing.acode, filing.corp_code, filing._rows + virtual_rows(spec, filing), filing._root, filing.form_name)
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
            if item.get("llm") is not None:
                ref = item.get("from")
                subject = (row_nodes.get(ref) or doc_nodes.get(ref)) if ref is not None else None
                text = _resolve(item["text"], doc, filing, cells)
                if (ref is not None and subject is None) or text is None:
                    continue
                rel = item["llm"]
                types = _prop_types(schema, "relationships", rel)
                sets = {k: coerce_value(_resolve(v, doc, filing, cells), types.get(k)) for k, v in (item.get("set") or {}).items()}
                out.append(
                    {
                        "source_id": f"opendart:docmap:{rcept_no}:{suffix}",
                        "text": str(text),
                        "fields": {
                            "_llm": {
                                "relationship": rel,
                                "from_type": schema["relationships"][rel]["from"],
                                **({"from_keys": subject[1]} if subject else {}),
                                "to_type": schema["relationships"][rel]["to"],
                                "fill": list(item.get("fill") or []),
                                "set": {k: v for k, v in sets.items() if v is not None},
                            }
                        },
                    }
                )
                continue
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
                if any(n is None for n in ends) or (rel == "RELATED_PERSON" and ends[0] == ends[1]):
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
