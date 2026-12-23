"""OpenDART HTTP: 끊긴 연결은 backoff 후 재시도한다 (no live network)."""

from __future__ import annotations

import http.client
import io
import urllib.error
from typing import Any

import pytest

from pipeline.fetch_source import FetchSourceError
from pipeline.opendart import fetch, fnltt


class _Resp(io.BytesIO):
    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _flaky(failures: list[BaseException], body: bytes):
    calls: list[str] = []

    def open_(req: Any, timeout: float = 0) -> _Resp:
        calls.append(req.full_url)
        if len(calls) <= len(failures):
            raise failures[len(calls) - 1]
        return _Resp(body)

    return open_, calls


def test_json_getter_retries_remote_disconnect_with_growing_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_, calls = _flaky(
        [http.client.RemoteDisconnected("closed"), ConnectionResetError("reset")],
        b'{"status": "000"}',
    )
    monkeypatch.setattr(fetch.urllib.request, "urlopen", open_)
    sleeps: list[float] = []
    getter = fetch.UrllibJsonGetter(sleep=sleeps.append)

    assert getter.get_json(f"{fetch.OPENDART_BASE}/company.json", {"corp_code": "1"}) == {
        "status": "000"
    }
    assert len(calls) == 3
    assert len(sleeps) == 2 and 0 < sleeps[0] < sleeps[1]


def test_json_getter_gives_up_as_fetch_error_after_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_, calls = _flaky([http.client.RemoteDisconnected("closed")] * 10, b"{}")
    monkeypatch.setattr(fetch.urllib.request, "urlopen", open_)
    getter = fetch.UrllibJsonGetter(sleep=lambda _s: None)

    with pytest.raises(FetchSourceError, match="opendart request failed"):
        getter.get_json(f"{fetch.OPENDART_BASE}/company.json", {})
    assert len(calls) == fetch.RETRY_ATTEMPTS


def test_json_getter_does_not_retry_client_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    err = urllib.error.HTTPError("u", 404, "nf", {}, None)  # type: ignore[arg-type]
    open_, calls = _flaky([err] * 10, b"{}")
    monkeypatch.setattr(fetch.urllib.request, "urlopen", open_)

    with pytest.raises(FetchSourceError):
        fetch.UrllibJsonGetter(sleep=lambda _s: None).get_json(f"{fetch.OPENDART_BASE}/x.json", {})
    assert len(calls) == 1


def test_fnltt_session_retries_dropped_zip_download() -> None:
    session = fnltt.FnlttSession(sleep=lambda _s: None)
    open_, calls = _flaky([http.client.RemoteDisconnected("closed")], b"PK\x03\x04")
    session._opener.open = open_  # type: ignore[method-assign]

    assert session.download("x.zip") == b"PK\x03\x04"
    assert len(calls) == 2
