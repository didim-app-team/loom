"""dart4 XML/ZIP loader and coded-cell seeds for the dart tenant."""

from __future__ import annotations

import io
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path

BARE_AMP = re.compile(r"&(?!(?:[A-Za-z][A-Za-z0-9]*|#\d+|#[xX][0-9A-Fa-f]+);)")
XML_ENCODING = re.compile(rb"""<\?xml[^>]*encoding=["']([A-Za-z0-9_\-]+)["']""", re.IGNORECASE)
TITLE_TAG = re.compile(r"<(/?)TITLE(?=[\s>/])", re.IGNORECASE)
SPACE = re.compile(r"\s+")
RCEPT = re.compile(r"^(\d{14})$")
YYYYMM = re.compile(r"^(?:19|20)\d{2}(?:0[1-9]|1[0-2])$")
YYMMDD = re.compile(r"^(\d{2})(0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$")
YMD = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
NULLS = ("", "-")
CELL_TAGS = {"td", "th", "te", "tu"}
SKIP_TAGS = {"colgroup", "col", "image", "img", "pgbrk", "summary"}
TEXT_TAGS = {"p", "cover-title", "document-name", "company-name", "dart-title"}


def load_dart_source(path: Path) -> str:
    parsed = parse_dart(path)
    lines = []
    rcept = receipt_no(path)
    if rcept:
        lines.append(f"접수번호: {rcept}")
    if parsed["document_name"]:
        lines.append(f"문서명: {parsed['document_name']}")
    if parsed["company_name"]:
        lines.append(f"회사명: {parsed['company_name']}")
    if parsed["corp_code"]:
        lines.append(f"고유번호: {parsed['corp_code']}")
    lines.extend(parsed["blocks"])
    return "\n".join(line for line in lines if line).strip() + "\n"


def seed_dart_instances(ontology: dict, path: Path, text: str) -> dict:
    parsed = parse_dart(path)
    entity_types = {item["name"]: item for item in ontology.get("entities") or []}
    rel_types = {item["name"]: item for item in ontology.get("relationships") or []}
    entities: list[dict] = []
    relationships: list[dict] = []
    source = path.name
    rcept = receipt_no(path)
    corp = parsed["corp_code"]
    company = parsed["company_name"]

    if "Organization" in entity_types and corp and company:
        props = {"ext_id": corp, "name": company}
        stock = first_code(parsed, "CRP_CD")
        if stock and "stock_code" in prop_names(entity_types["Organization"]):
            props["stock_code"] = stock
        entities.append(entity("Organization", props, source, quote_line(text, company, corp)))

    if "Filing" in entity_types and rcept:
        props = {"ext_id": rcept}
        if parsed["document_name"] and "form" in prop_names(entity_types["Filing"]):
            props["form"] = parsed["document_name"]
        entities.append(entity("Filing", props, source, quote_line(text, rcept, parsed["document_name"])))

    cells = cell_map(parsed["codes"])

    def val(code: str, row: dict | None = None) -> str:
        return (row or cells).get(code, ("", ""))[0]

    def txt(code: str, row: dict | None = None) -> str:
        return (row or cells).get(code, ("", ""))[1]

    def link(rel: str, src: tuple[str, str], props: dict, quote: str) -> None:
        if rel in rel_types:
            relationships.append(relationship(rel, src, ("Organization", corp), typed(rel_types[rel], props), source, quote))

    def person(name: str, birth: str, quote: str) -> tuple[str, str] | None:
        birth_ym = to_birth_ym(birth)
        if "Person" not in entity_types or not name or not birth_ym:
            return None
        ext_id = f"{corp}:{name}:{birth_ym}"
        props = typed(entity_types["Person"], {"ext_id": ext_id, "name": name, "birth_ym": birth_ym})
        entities.append(entity("Person", {"ext_id": ext_id, **props}, source, quote))
        return ("Person", ext_id)

    if corp and parsed["document_code"] == "00634":
        kind, name, ident = val("IFR_TP"), val("IFR_NM"), val("IFR_ID2")
        quote = quote_line(text, name, ident)
        stake = {"holder_role": txt("MAIN_SH"), "as_of": val("RPT_REF_DT")}
        holder = val("MAIN_SH") in ("1", "2")
        if kind in ("D", "F"):
            who = person(name, ident, quote)
            if who and val("STF_RYN") in ("Y", "N"):
                officer = {
                    "position": val("STF_PSM"),
                    "registered": val("STF_RYN"),
                    "appointed_at": val("STF_APT_DT"),
                    "resigned_at": val("STF_RET_DT"),
                }
                link("OFFICER_OF", who, officer, quote)
            if who and holder:
                link("PERSON_HOLDS_STAKE", who, stake, quote)
        elif kind in ("I", "K", "Y", "N", "O") and holder and name and ident:
            if "Organization" in entity_types and "HOLDS_STAKE" in rel_types:
                ext_id = f"{kind}:{ident}"
                props = typed(entity_types["Organization"], {"ext_id": ext_id, "name": name})
                entities.append(entity("Organization", {"ext_id": ext_id, **props}, source, quote))
                link("HOLDS_STAKE", ("Organization", ext_id), stake, quote)

    if corp and parsed["document_code"] == "12020":
        rows: dict[int, list[dict]] = {}
        for item in parsed["codes"]:
            rows.setdefault(item["row"], []).append(item)
        for items in rows.values():
            row = cell_map(items)
            for prefix in ("DSM", "ELC"):
                name = val(f"{prefix}_NM", row)
                quote = quote_line(text, name, txt(f"{prefix}_BTH", row))
                who = person(name, val(f"{prefix}_BTH", row), quote)
                if not who:
                    continue
                officer = {"position": "독립이사", "appointed_at": val("TRM_BGN_DT", row)}
                if prefix == "DSM":
                    officer |= {"resigned_at": val("TRM_END_DT", row), "reason": txt("DSM_RSN", row), "status": "전직"}
                else:
                    officer |= {"reason": txt("ELC_GBN", row), "status": "현직"}
                link("OFFICER_OF", who, officer, quote)

    if "FILED_BY" in rel_types and rcept and corp:
        relationships.append(
            relationship("FILED_BY", ("Filing", rcept), ("Organization", corp), {}, source, quote_line(text, rcept, company))
        )
    return {"entities": entities, "relationships": relationships}


def parse_dart(path: Path) -> dict:
    raw = read_xml_bytes(path)
    text = decode_xml(raw)
    repaired = TITLE_TAG.sub(r"<\1DART-TITLE", BARE_AMP.sub("&amp;", text))
    reader = DartReader()
    reader.feed(repaired)
    reader.close()
    return reader.result()


def read_xml_bytes(path: Path) -> bytes:
    if path.suffix.lower() != ".zip":
        return path.read_bytes()
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".xml")]
        if not names:
            raise ValueError(f"{path} has no XML file")
        preferred = f"{path.stem}.xml"
        chosen = next((name for name in names if Path(name).name.lower() == preferred.lower()), None)
        if chosen is None:
            numbered = [name for name in names if RCEPT.match(Path(name).stem)]
            chosen = numbered[0] if len(numbered) == 1 else names[0]
        return archive.read(chosen)


def decode_xml(raw: bytes) -> str:
    candidates: list[str] = []
    declared = XML_ENCODING.search(raw[:200])
    if declared:
        candidates.append(declared.group(1).decode("ascii").lower())
    candidates.extend(["utf-8", "cp949"])
    for encoding in dict.fromkeys(candidates):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def receipt_no(path: Path) -> str:
    match = RCEPT.match(path.stem)
    return match.group(1) if match else ""


def first_code(parsed: dict, code: str) -> str:
    for item in parsed["codes"]:
        if item["code"] == code and item["text"]:
            return item["text"]
    return ""


def cell_map(codes: list[dict]) -> dict[str, tuple[str, str]]:
    """코드마다 처음 나온 칸의 (값, 표시 글). 빈 칸과 `-`는 빈 문자열이다."""
    cells: dict[str, tuple[str, str]] = {}
    for item in codes:
        value = item["unitvalue"] or item["text"]
        pair = tuple("" if part in NULLS else part for part in (value, item["text"]))
        cells.setdefault(item["code"] or item["unit"], pair)
    return cells


def to_birth_ym(value: str) -> str:
    if YYYYMM.match(value):
        return value
    match = YYMMDD.match(value)
    if not match:
        return ""
    yy, mm = match.groups()
    return f"{'20' if int(yy) < 20 else '19'}{yy}{mm}"


def typed(spec: dict, props: dict) -> dict:
    types = {item["name"]: item.get("type") for item in spec.get("properties") or []}
    out: dict = {}
    for name, value in props.items():
        if name not in types or not value:
            continue
        if types[name] == "bool":
            if value in ("Y", "N"):
                out[name] = value == "Y"
        elif types[name] == "date":
            match = YMD.match(value)
            if match:
                out[name] = "-".join(match.groups())
        else:
            out[name] = value
    return out


def prop_names(spec: dict) -> set[str]:
    return {item["name"] for item in spec.get("properties") or []}


def quote_line(text: str, *needles: str) -> str:
    wanted = [item for item in needles if item]
    for line in text.splitlines():
        if wanted and all(item in line for item in wanted):
            return line
    for line in text.splitlines():
        if any(item in line for item in wanted):
            return line
    return wanted[0] if wanted else text.strip()


def entity(type_name: str, props: dict, source: str, quote: str) -> dict:
    return {
        "type": type_name,
        "id_keys": {"ext_id": props["ext_id"]},
        "properties": props,
        "evidence": [{"source": source, "quote": quote}],
    }


def relationship(type_name: str, src: tuple[str, str], dst: tuple[str, str], props: dict, source: str, quote: str) -> dict:
    return {
        "type": type_name,
        "from": {"type": src[0], "id_keys": {"ext_id": src[1]}},
        "to": {"type": dst[0], "id_keys": {"ext_id": dst[1]}},
        "properties": props,
        "evidence": [{"source": source, "quote": quote}],
    }


def clean(text: str) -> str:
    return SPACE.sub(" ", text).strip()


class DartReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.codes: list[dict] = []
        self.document_name = ""
        self.document_code = ""
        self._row_no = 0
        self.company_name = ""
        self.corp_code = ""
        self._skip = 0
        self._text_tag = ""
        self._text_parts: list[str] = []
        self._row: list[str] | None = None
        self._cell_tag = ""
        self._cell_attrs: dict[str, str] = {}
        self._cell_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        if name in SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        attr = {key.lower(): value or "" for key, value in attrs}
        if name == "company-name":
            self.corp_code = attr.get("aregcik", "")
        if name == "document-name":
            self.document_code = attr.get("acode", "")
        if name == "tr":
            self._flush_text()
            self._row = []
            self._row_no += 1
            return
        if name in CELL_TAGS:
            self._cell_tag = name
            self._cell_attrs = attr
            self._cell_parts = []
            return
        if name in TEXT_TAGS and not self._cell_tag:
            self._flush_text()
            self._text_tag = name
            self._text_parts = []

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name in SKIP_TAGS and self._skip:
            self._skip -= 1
            return
        if self._skip:
            return
        if name in CELL_TAGS and self._cell_tag:
            value = clean("".join(self._cell_parts))
            if self._row is not None:
                self._row.append(value)
            code = self._cell_attrs.get("acode", "")
            unit = self._cell_attrs.get("aunit", "")
            if code or unit:
                self.codes.append(
                    {
                        "code": code,
                        "unit": unit,
                        "unitvalue": self._cell_attrs.get("aunitvalue", ""),
                        "text": value,
                        "row": self._row_no,
                    }
                )
            self._cell_tag = ""
            self._cell_parts = []
            return
        if name == "tr" and self._row is not None:
            cells = [cell for cell in self._row if cell]
            if cells:
                self.blocks.append(" | ".join(self._row).strip(" |"))
            self._row = None
            return
        if name == self._text_tag:
            self._flush_text()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._cell_tag:
            self._cell_parts.append(data)
            return
        if self._text_tag:
            self._text_parts.append(data)

    def _flush_text(self) -> None:
        if not self._text_tag:
            return
        value = clean("".join(self._text_parts))
        tag = self._text_tag
        self._text_tag = ""
        self._text_parts = []
        if not value:
            return
        if tag == "document-name":
            self.document_name = value
            return
        if tag == "company-name":
            self.company_name = value
            return
        if tag in {"cover-title", "dart-title"}:
            self.blocks.append(f"## {value}")
            return
        self.blocks.append(value)

    def result(self) -> dict:
        self._flush_text()
        return {
            "document_name": self.document_name,
            "document_code": self.document_code,
            "company_name": self.company_name,
            "corp_code": self.corp_code,
            "blocks": self.blocks,
            "codes": self.codes,
        }
