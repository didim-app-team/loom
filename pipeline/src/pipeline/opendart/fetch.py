"""Open DART fetch adapter — company · exctvSttus → ingest documents."""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence, TypeVar

from pipeline.fetch_source import FetchSourceError, HttpJsonGetter
from pipeline.opendart.keys import organization_ext_id, person_ext_id

OPENDART_BASE = "https://opendart.fss.or.kr/api"
_EMPTY_STATUS = "013"
_OK_STATUS = "000"

# OpenDART는 호출이 몰리면 응답 없이 연결을 끊는다. 대기 5·10·20·40s.
RETRY_ATTEMPTS = 5
RETRY_BASE_DELAY_SEC = 5.0
TRANSIENT_ERRORS = (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError)

T = TypeVar("T")


def with_backoff(
    call: Callable[[], T],
    *,
    attempts: int = RETRY_ATTEMPTS,
    base_delay: float = RETRY_BASE_DELAY_SEC,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """끊김·타임아웃·5xx·429만 재시도. 다른 HTTP 오류와 마지막 실패는 그대로 올린다."""
    for attempt in range(attempts):
        try:
            return call()
        except urllib.error.HTTPError as exc:
            if (exc.code < 500 and exc.code != 429) or attempt == attempts - 1:
                raise
        except TRANSIENT_ERRORS:
            if attempt == attempts - 1:
                raise
        sleep(base_delay * 2**attempt)
    raise AssertionError("unreachable")


class UrllibJsonGetter:
    """GET JSON from Open DART. Failures are often HTTP 200 + ``status``."""

    def __init__(self, *, sleep: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep

    def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]:
        query = urllib.parse.urlencode(dict(params))
        req = urllib.request.Request(
            f"{url}?{query}",
            headers={"User-Agent": "loom-pipeline"},
        )

        def read() -> bytes:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()

        try:
            body = with_backoff(read, sleep=self._sleep)
        except TRANSIENT_ERRORS as exc:
            raise FetchSourceError(f"opendart request failed: {getattr(exc, 'reason', exc)}") from exc
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FetchSourceError("opendart response is not JSON") from exc
        if not isinstance(payload, dict):
            raise FetchSourceError("opendart JSON must be an object")
        return payload


def payload_or_empty(payload: Mapping[str, Any], *, api: str) -> dict[str, Any] | None:
    status = str(payload.get("status") or "")
    if status == _OK_STATUS:
        return dict(payload)
    if status == _EMPTY_STATUS:
        return None
    message = str(payload.get("message") or "")
    raise FetchSourceError(f"opendart {api} status {status}: {message}".strip())


def documents_from_opendart(
    *,
    corp_code: str,
    company: Mapping[str, Any] | None,
    executives: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    if not isinstance(corp_code, str) or not corp_code:
        raise FetchSourceError("corp_code must be a non-empty string")
    docs: list[dict[str, Any]] = []
    org_name = ""
    if company:
        org_name = str(company.get("corp_name") or "")
        ceo = str(company.get("ceo_nm") or "")
        text = f"{org_name} 대표이사 {ceo}".strip()
        docs.append(
            {
                "source_id": f"opendart:company:{corp_code}",
                "text": text,
                "fields": {
                    "type": "Organization",
                    "ext_id": organization_ext_id(corp_code),
                    "name": org_name,
                },
            }
        )
    rows: Sequence[Any] = ()
    if executives:
        raw_list = executives.get("list") or []
        if isinstance(raw_list, list):
            rows = raw_list
        if not org_name and rows:
            first = rows[0]
            if isinstance(first, Mapping):
                org_name = str(first.get("corp_name") or "")
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        nm = str(row.get("nm") or "").strip()
        birth = str(row.get("birth_ym") or "").strip()
        if not nm:
            continue
        ext_id = person_ext_id(corp_code, nm, birth)
        org_ext = organization_ext_id(corp_code)
        docs.append(
            {
                "source_id": f"opendart:exctv:{ext_id}",
                "text": f"{nm} works at {org_name}".strip(),
                "fields": {"type": "Person", "ext_id": ext_id, "name": nm},
            }
        )
        docs.append(
            {
                "source_id": f"opendart:officer_of:{ext_id}",
                "text": f"{nm} works at {org_name}".strip(),
                "fields": {
                    "rel_type": "OFFICER_OF",
                    "from_type": "Person",
                    "to_type": "Organization",
                    "from_keys": {"ext_id": ext_id},
                    "to_keys": {"ext_id": org_ext},
                },
            }
        )
    return docs


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def opendart_source(plan: Mapping[str, Any]) -> dict[str, Any] | None:
    for item in plan.get("sources") or []:
        if isinstance(item, Mapping) and item.get("type") == "opendart":
            return dict(item)
    return None


def fetch_opendart_documents(
    source: Mapping[str, Any],
    *,
    getter: HttpJsonGetter,
    secret: str,
    out_dir: Path,
    corp_codes: Sequence[str] | None = None,
) -> tuple[list[dict[str, Any]], str, str]:
    sample = source.get("sample") or {}
    if not isinstance(sample, Mapping):
        raise FetchSourceError("opendart sample must be a mapping")
    codes = list(corp_codes) if corp_codes is not None else list(sample.get("corp_codes") or [])
    if not codes:
        raise FetchSourceError("opendart sample.corp_codes is required")
    year = str(sample.get("bsns_year") or "")
    reprt = str(sample.get("reprt_code") or "")
    apis = list(sample.get("apis") or ["company", "exctvSttus"])
    if "exctvSttus" in apis and (not year or not reprt):
        raise FetchSourceError("opendart sample needs bsns_year and reprt_code")

    docs: list[dict[str, Any]] = []
    raw_root = out_dir / "raw"
    for code in codes:
        if not isinstance(code, str) or not code:
            raise FetchSourceError("corp_code must be a string")
        company_payload: dict[str, Any] | None = None
        exec_payload: dict[str, Any] | None = None
        if "company" in apis:
            raw_company = getter.get_json(
                f"{OPENDART_BASE}/company.json",
                {"crtfc_key": secret, "corp_code": code},
            )
            write_json(raw_root / "company" / f"{code}.json", raw_company)
            company_payload = payload_or_empty(raw_company, api="company")
        if "exctvSttus" in apis:
            raw_exec = getter.get_json(
                f"{OPENDART_BASE}/exctvSttus.json",
                {
                    "crtfc_key": secret,
                    "corp_code": code,
                    "bsns_year": year,
                    "reprt_code": reprt,
                },
            )
            write_json(raw_root / "exctv_sttus" / f"{code}_{year}_{reprt}.json", raw_exec)
            exec_payload = payload_or_empty(raw_exec, api="exctvSttus")
        docs.extend(
            documents_from_opendart(
                corp_code=code,
                company=company_payload,
                executives=exec_payload,
            )
        )
    return docs, year, reprt
