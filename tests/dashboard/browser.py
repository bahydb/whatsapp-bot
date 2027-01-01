"""
Opens the dashboard in a real browser that nobody sees, with an empty bot behind it and a pretend WAHA.

    with open_site() as site:
        person = Person(site.new_page())
        person.go_to("My commands")
"""

import base64
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

try:
    from playwright.sync_api import expect, sync_playwright

    expect.set_options(timeout=20000)  # a busy computer is slow
except ImportError:
    sync_playwright = None  # then these tests are skipped, see conftest.py

PROJECT = Path(__file__).resolve().parents[2]
PASSWORD = "browser-test-1"
DOT = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


class PretendWaha(BaseHTTPRequestHandler):
    """Answers like WAHA. `status` is the status of WhatsApp, `asked` what the bot wanted, like "POST /api/sessions"."""

    status = "WORKING"
    asked: list = []
    webhooks: list = []

    def _answer(self, data, kind="application/json"):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        session = {
            "name": "default", "status": self.status, "config": {"webhooks": self.webhooks}, "engine": {"engine": "WEBJS"},
            "me": {"id": "15550001111@c.us", "pushName": "Test Bot"} if self.status == "WORKING" else None,
        }
        path = self.path.split("?")[0]
        if path.endswith("/auth/qr"):
            self._answer(DOT, "image/png")
        elif path.startswith("/api/sessions"):
            self._answer([session] if path == "/api/sessions" else session)
        else:
            self._answer([])

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        type(self).asked.append(f"{self.command} {self.path}")
        if self.command == "PUT":
            type(self).webhooks = json.loads(body)["config"]["webhooks"]
        self._answer({"id": "message"})

    do_PUT = do_POST

    def log_message(self, *args):
        pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _open_browser(playwright):
    """The browser of this computer, or the one that Playwright brings along. None when there is no browser."""
    for channel in ("msedge", "chrome", None):
        with suppress(Exception):
            return playwright.chromium.launch(channel=channel, headless=True)
    return None


class Site:
    def __init__(self, browser, address):
        self.browser, self.address, self.waha, self.problems = browser, address, PretendWaha, []

    def new_page(self, language="en", width=1280, height=850, login=True):
        """A new visitor. Everything that goes wrong in the browser is written to `problems`."""
        context = self.browser.new_context(
            viewport={"width": width, "height": height}, has_touch=width < 500, permissions=["clipboard-read", "clipboard-write"]
        )
        context.set_default_timeout(20000)
        context.add_init_script(f"localStorage.getItem('waha_lang') || localStorage.setItem('waha_lang', '{language}')")
        page = context.new_page()
        page.on("pageerror", lambda error: self.problems.append(f"script error: {error}"))
        page.on("console", lambda line: self.problems.append(line.text) if "Alpine" in line.text else None)
        if login:
            context.request.post(f"{self.address}/api/login", data={"username": "admin", "password": PASSWORD})
        page.goto(self.address)
        return page


class Person:
    """Somebody who uses the dashboard: finds things by the words on the page."""

    def __init__(self, page):
        self.page = page
        self.window = page.locator("dialog[open]").last

    def go_to(self, name):
        self.page.get_by_role("navigation").get_by_role("button", name=name).click()
        expect(self.page.get_by_role("heading", level=1)).to_have_text(name)
        expect(self.page.locator(".loading")).to_be_hidden()
        expect(self.page.locator(".tab-page").locator("visible=true")).to_have_count(1)  # the old page has faded out

    def click(self, name, place=None):
        (place or self.page).get_by_role("button", name=name, exact=True).locator("visible=true").first.click()

    def field(self, name, place=None):
        """The field below this name."""
        titles = (place or self.page).locator("label.field > span").filter(has_text=re.compile(f"^{re.escape(name)}"))
        return titles.locator("visible=true").first.locator("xpath=..").locator("input, textarea, select").first

    def switch(self, name, place=None):
        lines = (place or self.page).locator(".option").filter(has_text=re.compile(f"^\\s*{re.escape(name)}"))
        return lines.locator("visible=true").first.locator(".switch")

    def sees(self, text):
        expect(self.page.get_by_text(text).locator("visible=true").first).to_be_visible()

    def is_told(self, text):
        """A short message in the corner."""
        expect(self.page.locator(".toast").filter(has_text=text).first).to_be_visible()

    def saved(self, address):
        return self.page.context.request.get(f"{self.page.url.split('#')[0]}api/{address}", max_retries=3).json()


def picture(color="orange", kind="PNG"):
    file = io.BytesIO()
    Image.new("RGB", (400, 300), color).save(file, kind)
    return file.getvalue()


@contextmanager
def open_site():
    waha = ThreadingHTTPServer(("127.0.0.1", 0), PretendWaha)
    threading.Thread(target=waha.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{_free_port()}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        settings = {
            **os.environ, "BOT_DATA_DIR": folder, "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": PASSWORD,
            "WAHA_URL": f"http://127.0.0.1:{waha.server_port}", "WAHA_WEBHOOK_URL": f"{address}/webhook", "GEMINI_API_KEY": "",
            "ADMIN_PHONE_NUMBER": "", "HTTPS_PROXY": "http://127.0.0.1:9",  # nothing on the internet is asked
        }
        settings.pop("BOT_DB_PATH", None)  # the other tests have set it to their own database
        command = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", address.rsplit(":", 1)[1], "--log-level", "warning"]
        bot = subprocess.Popen(command, cwd=PROJECT, env=settings, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                try:
                    urllib.request.urlopen(address)
                    break
                except OSError:
                    time.sleep(0.1)
            with sync_playwright() as playwright:
                browser = _open_browser(playwright)
                yield Site(browser, address) if browser else None
                if browser:
                    browser.close()
        finally:
            bot.kill()
            bot.wait()
            waha.shutdown()
