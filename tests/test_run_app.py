"""Proxy companion apps cleanly without double compression or dropped headers."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from pqsetup.api import create_app
from pqsetup.managed_run import ManagedRun


def _make_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    handler,
):
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        ManagedRun,
        "open_app",
        lambda self, tool, stage: "http://companion.local",
    )
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    return create_app(run_directory=tmp_path)


def test_proxy_forwards_accept_and_requests_identity_for_sse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []
    event_stream = b"data: " + b"x" * 1500 + b"\n\n"

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            content=event_stream,
            headers={"content-type": "text/event-stream"},
        )

    with TestClient(_make_app(tmp_path, monkeypatch, upstream)) as client:
        response = client.get(
            "/run-app/enalyzer/1/api/events",
            headers={"Accept": "text/event-stream", "Accept-Encoding": "gzip"},
        )

    assert response.status_code == 200
    assert seen[0].headers["accept"] == "text/event-stream"
    assert seen[0].headers["accept-encoding"] == "identity"
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "content-encoding" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    assert response.content == event_stream


def test_proxy_passes_through_metadata_headers_and_keeps_cache_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []
    payload = json.dumps({"note": "x" * 2000}).encode("utf-8")

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            content=payload,
            headers={
                "content-type": "application/json",
                "X-Dataset-Generation": "42",
                "ETag": '"gen-42"',
                "Last-Modified": "Mon, 01 Dec 2025 12:00:00 GMT",
                "Cache-Control": "public, max-age=60",
            },
        )

    with TestClient(_make_app(tmp_path, monkeypatch, upstream)) as client:
        response = client.get(
            "/run-app/viewer/1/api/manifest",
            headers={"Accept": "application/json", "Accept-Encoding": "gzip"},
        )

    assert response.status_code == 200
    assert seen[0].headers["accept"] == "application/json"
    assert seen[0].headers["accept-encoding"] == "identity"
    assert response.headers["x-dataset-generation"] == "42"
    assert response.headers["etag"] == '"gen-42"'
    assert response.headers["last-modified"] == "Mon, 01 Dec 2025 12:00:00 GMT"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-encoding"] == "gzip"
    assert response.json() == {"note": "x" * 2000}


def test_proxy_does_not_forward_upstream_content_encoding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def upstream(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=gzip.compress(b'{"ok": true}'),
            headers={
                "content-type": "application/json",
                "content-encoding": "gzip",
                "x-dataset-generation": "7",
            },
        )

    with TestClient(_make_app(tmp_path, monkeypatch, upstream)) as client:
        response = client.get(
            "/run-app/enalyzer/1/api/meta",
            headers={"Accept-Encoding": "identity"},
        )

    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.headers["x-dataset-generation"] == "7"
    assert response.json() == {"ok": True}


def test_proxy_keeps_html_and_asset_cache_control_with_validators(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(
                200,
                content=b'<html><script src="/assets/app-12345678.js"></script></html>',
                headers={
                    "content-type": "text/html",
                    "ETag": '"idx-1"',
                    "Last-Modified": "Mon, 01 Dec 2025 12:00:00 GMT",
                },
            )
        return httpx.Response(
            200,
            content=b"console.log(1);",
            headers={
                "content-type": "application/javascript",
                "ETag": '"js-1"',
            },
        )

    with TestClient(_make_app(tmp_path, monkeypatch, upstream)) as client:
        page = client.get("/run-app/viewer/1/", headers={"Accept-Encoding": "identity"})
        asset = client.get(
            "/run-app/viewer/1/assets/app-12345678.js",
            headers={"Accept-Encoding": "identity"},
        )

    assert page.status_code == 200
    assert 'src="/run-app/viewer/1/assets/app-12345678.js"' in page.text
    assert page.headers["cache-control"] == "no-cache"
    assert page.headers["etag"] == '"idx-1"'
    assert page.headers["last-modified"] == "Mon, 01 Dec 2025 12:00:00 GMT"

    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert asset.headers["etag"] == '"js-1"'
