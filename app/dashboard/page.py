"""
Builds the dashboard website from the small files in web/.

- web/index.html is the page. "<!-- include: parts/x.html -->" is replaced by that file.
- All CSS files become one styles.css, all JavaScript files one scripts.js.
- Every address gets "?v=<fingerprint>". Browsers may keep such a file for a year, because a
  changed file gets a new address.
- "{{version}}" is the fingerprint of the whole page. An open page compares it with page_version(), see js/update.js.

Everything is built once and kept in memory. Restart the bot to see a change.
"""

import hashlib
import mimetypes
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, Tuple

from fastapi import Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers

from app.core.auth import get_session_user
from app.core.config import SESSION_COOKIE_NAME

WEB_DIR = Path(__file__).resolve().parent / "web"
CSS_FILES = ("fonts", "colors", "base", "components", "layout", "movement")
JS_FILES = (
    "i18n", "i18n_features", "i18n_schedule", "helpers", "theme", "toasts", "menu", "auth", "update", "waha", "commands",
    "schedule", "media", "blacklist", "features", "settings", "messages", "movement", "app",
)
BUNDLE_TYPES = {"styles.css": "text/css; charset=utf-8", "scripts.js": "application/javascript; charset=utf-8"}

INCLUDE = re.compile(r"<!--\s*include:\s*(\S+)\s*-->")
FILE_ADDRESS = re.compile(r"/static/([\w./-]+)")

ONE_YEAR = "public, max-age=31536000, immutable"
ONE_HOUR = "public, max-age=3600"

mimetypes.add_type("font/woff2", ".woff2")  # Windows does not know this file type


def _fingerprint(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:10]


def _read(*names: str) -> str:
    return "\n\n".join((WEB_DIR / name).read_text(encoding="utf-8").rstrip() for name in names) + "\n"


def _with_versions(text: str, bundles: Dict[str, str]) -> str:
    """Adds ?v=<fingerprint> to every /static/ address in the text."""

    def add_version(found: re.Match) -> str:
        name = found.group(1)
        if name in bundles:
            return f"{found.group(0)}?v={_fingerprint(bundles[name].encode())}"
        file = WEB_DIR / name
        return f"{found.group(0)}?v={_fingerprint(file.read_bytes())}" if file.is_file() else found.group(0)

    return FILE_ADDRESS.sub(add_version, text)


@lru_cache(maxsize=1)
def _build() -> Dict[str, Tuple[str, str]]:
    """Returns {name: (text, ETag)} of the page and the two bundles."""
    bundles = {
        "styles.css": _with_versions(_read(*(f"css/{name}.css" for name in CSS_FILES)), {}),
        "scripts.js": _read(*(f"js/{name}.js" for name in JS_FILES)),
    }
    page = _read("index.html")
    while INCLUDE.search(page):
        page = INCLUDE.sub(lambda found: _read(found.group(1)), page)
    page = _with_versions(page, bundles)
    files = {"index.html": page.replace("{{version}}", _fingerprint(page.encode())), **bundles}
    return {name: (text, f'"{_fingerprint(text.encode())}"') for name, text in files.items()}


def page_version() -> str:
    """The version of the page that the bot has now. It changes when any file of the website changes."""
    return re.search(r'data-version="(\w+)"', _build()["index.html"][0])[1]


def _answer(name: str, headers: Headers, cache: str) -> Response:
    """Sends a built file, or only "304: not changed" when the browser already has it."""
    text, etag = _build()[name]
    ours = {"ETag": etag, "Cache-Control": cache}
    if etag in headers.get("if-none-match", ""):
        return Response(status_code=304, headers=ours)
    if name in BUNDLE_TYPES:
        return Response(text, media_type=BUNDLE_TYPES[name], headers=ours)
    return HTMLResponse(text, headers=ours)


def serve_dashboard_page(request: Request) -> Response:
    return _answer("index.html", request.headers, "no-cache")  # no-cache: ask every time if it changed


class DashboardFiles(StaticFiles):
    """Serves /static/: the two bundles, the fonts and Alpine.js."""

    async def get_response(self, path: str, scope) -> Response:
        cache = ONE_YEAR if b"v=" in scope.get("query_string", b"") else ONE_HOUR
        name = path.replace("\\", "/").lstrip("/")
        if name in BUNDLE_TYPES:
            return _answer(name, Headers(scope=scope), cache)
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = cache
        return response


class PrivateFiles(StaticFiles):
    """Serves /assets/: the photos and files of the media library, only for people who are logged in."""

    async def get_response(self, path: str, scope) -> Response:
        if not get_session_user(Request(scope).cookies.get(SESSION_COOKIE_NAME)):
            return Response("Please log in to the dashboard first.", status_code=401)
        return await super().get_response(path, scope)
