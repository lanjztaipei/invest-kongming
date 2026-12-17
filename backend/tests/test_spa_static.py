"""Tests for FastAPI frontend static file hosting and SPA fallback routing."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from tests.conftest import ClientFactory


def _build_static_fixture(tmp_path: Path, *, with_assets: bool = True) -> Path:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='root'>Invest Kongming SPA</div></body></html>",
        encoding="utf-8",
    )
    (static_dir / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    if with_assets:
        assets_dir = static_dir / "assets"
        assets_dir.mkdir()
        (assets_dir / "app-abc123.js").write_text("console.log('kongming');\n", encoding="utf-8")
        (assets_dir / "style-def456.css").write_text("body { margin: 0; }\n", encoding="utf-8")
    # Sibling file outside static_dir used to verify path traversal protection
    (tmp_path / "secret.txt").write_text("TOP_SECRET_CONTENT", encoding="utf-8")
    (tmp_path / "static_secret.txt").write_text("PREFIX_ESCAPE_SECRET", encoding="utf-8")
    return static_dir


def test_spa_serves_index_routes_and_static_assets(
    tmp_path: Path,
    make_client: ClientFactory,
) -> None:
    static_dir = _build_static_fixture(tmp_path)
    client = make_client(static_dir=static_dir)

    # Root index (GET and HEAD)
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "Invest Kongming SPA" in root_resp.text
    assert root_resp.headers["cache-control"] == "no-cache"

    head_resp = client.head("/")
    assert head_resp.status_code == 200
    assert head_resp.headers["cache-control"] == "no-cache"

    # Explicit /index.html also gets no-cache
    index_resp = client.get("/index.html")
    assert index_resp.status_code == 200
    assert "Invest Kongming SPA" in index_resp.text
    assert index_resp.headers["cache-control"] == "no-cache"

    # SPA client-side routes fall back to index.html (including symbol with dot and slash-only path)
    for route in ("/holdings", "/orders", "/holdings/BRK.B", "/calculator/draft", "///"):
        resp = client.get(route)
        assert resp.status_code == 200, f"Expected 200 for SPA route {route}"
        assert "Invest Kongming SPA" in resp.text
        assert resp.headers["cache-control"] == "no-cache"

    # Static assets under /assets
    js_resp = client.get("/assets/app-abc123.js")
    assert js_resp.status_code == 200
    assert "console.log('kongming')" in js_resp.text

    css_resp = client.get("/assets/style-def456.css")
    assert css_resp.status_code == 200
    assert "body { margin: 0; }" in css_resp.text

    # Root-level static file
    robots_resp = client.get("/robots.txt")
    assert robots_resp.status_code == 200
    assert "User-agent: *" in robots_resp.text


def test_spa_does_not_intercept_api_docs_health_or_missing_assets(
    tmp_path: Path,
    make_client: ClientFactory,
) -> None:
    static_dir = _build_static_fixture(tmp_path)
    client = make_client(static_dir=static_dir)

    # Health check
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    # Docs and OpenAPI endpoints remain intact and do not expose SPA catch-all
    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200
    assert "Swagger UI" in docs_resp.text

    redoc_resp = client.get("/redoc")
    assert redoc_resp.status_code == 200

    openapi_resp = client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    paths = openapi_resp.json()["paths"]
    assert "/" not in paths
    assert "/{full_path}" not in paths

    # Real API route continues working
    meta_resp = client.get("/api/v1/meta")
    assert meta_resp.status_code == 200
    assert meta_resp.json()["app_mode"] == "self_hosted"

    # Unknown API, docs subpaths, and missing assets MUST return JSON 404 (not index.html)
    for missing_path in (
        "/api",
        "/api/v1/unknown",
        "/api/v1/holdings/NOPE/extra",
        "/docs/nonexistent",
        "/redoc/nonexistent",
        "/assets/missing-chunk.js",
    ):
        resp = client.get(missing_path)
        assert resp.status_code == 404, f"Expected 404 for {missing_path}"
        assert resp.json() == {"code": "NOT_FOUND", "message": "Not Found"}


def test_spa_blocks_path_traversal(
    tmp_path: Path,
    make_client: ClientFactory,
) -> None:
    static_dir = _build_static_fixture(tmp_path)
    client = make_client(static_dir=static_dir)

    traversal_paths = (
        "/%2e%2e/secret.txt",
        "/%2e%2e/static_secret.txt",
        "/nested/%2e%2e/%2e%2e/secret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/..%5csecret.txt",
        "/%2e/index.html",
        "/%00index.html",
    )
    for bad_path in traversal_paths:
        resp = client.get(bad_path)
        assert resp.status_code == 404, f"Expected 404 for traversal path {bad_path}"
        assert "TOP_SECRET_CONTENT" not in resp.text
        assert "PREFIX_ESCAPE_SECRET" not in resp.text
        assert resp.json() == {"code": "NOT_FOUND", "message": "Not Found"}


def test_spa_blocks_resolved_escape_outside_static_root(
    tmp_path: Path,
    make_client: ClientFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    static_dir = _build_static_fixture(tmp_path)
    client = make_client(static_dir=static_dir)

    secret_file = (tmp_path / "secret.txt").resolve()
    escape_path = static_dir / "escape.txt"
    try:
        os.symlink(secret_file, escape_path)
    except OSError:
        # Windows without Developer Mode/admin cannot create symlinks; simulate resolved escape
        original_resolve = Path.resolve

        def fake_resolve(self: Path, strict: bool = False) -> Path:
            if self.name == "escape.txt":
                return secret_file
            return original_resolve(self, strict=strict)

        monkeypatch.setattr(Path, "resolve", fake_resolve)

    link_resp = client.get("/escape.txt")
    assert link_resp.status_code == 404
    assert "TOP_SECRET_CONTENT" not in link_resp.text
    assert link_resp.json() == {"code": "NOT_FOUND", "message": "Not Found"}


def test_spa_without_assets_subdirectory_still_returns_404_for_assets(
    tmp_path: Path,
    make_client: ClientFactory,
) -> None:
    static_dir = _build_static_fixture(tmp_path, with_assets=False)
    client = make_client(static_dir=static_dir)

    assert client.get("/").status_code == 200
    assert client.get("/orders").status_code == 200

    missing_asset = client.get("/assets/missing.js")
    assert missing_asset.status_code == 404
    assert missing_asset.json() == {"code": "NOT_FOUND", "message": "Not Found"}


def test_api_only_mode_when_static_dir_unset_or_missing_index(
    tmp_path: Path,
    make_client: ClientFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Unset static_dir -> pure API mode
    api_only_client = make_client(static_dir=None)
    assert api_only_client.get("/").status_code == 404
    assert api_only_client.get("/").json() == {"code": "NOT_FOUND", "message": "Not Found"}
    assert api_only_client.get("/holdings").status_code == 404
    assert api_only_client.get("/health").status_code == 200
    assert api_only_client.get("/docs").status_code == 200

    # Configured static_dir without index.html -> logs warning and stays API-only
    empty_dir = tmp_path / "empty_static"
    empty_dir.mkdir()
    with caplog.at_level(logging.WARNING, logger="app"):
        missing_index_client = make_client(static_dir=empty_dir)
    assert missing_index_client.get("/").status_code == 404
    assert any("does not contain index.html" in rec.message for rec in caplog.records)

    # Non-existent static_dir -> logs warning and stays API-only
    missing_dir = tmp_path / "does_not_exist"
    with caplog.at_level(logging.WARNING, logger="app"):
        nonexistent_client = make_client(static_dir=missing_dir)
    assert nonexistent_client.get("/").status_code == 404
