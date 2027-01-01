"""The dashboard is one page made of small files. Do they fit together, are all texts there in both languages, and is nothing private in them?"""

import re
import unittest
from urllib.parse import urlparse

from fastapi.testclient import TestClient

from app.bot_texts.commands import BUILTIN_COMMANDS_REGISTRY
from app.dashboard.page import WEB_DIR
from app.main import app


TEXT = re.compile(r"""^  '?([\w-]+)'?: \[(['"])(.*?)\2, (['"])(.*?)\4\],$""", re.M)


def _text_files():
    return "".join(file.read_text(encoding="utf-8") for file in sorted((WEB_DIR / "js").glob("i18n*.js")))


def _texts():
    """Every text of js/i18n.js and js/i18n_features.js: {name: (English, Arabic)}."""
    return {name: (english, arabic) for name, _, english, _, arabic in TEXT.findall(_text_files())}


def _page_and_scripts():
    files = [WEB_DIR / "index.html", *(WEB_DIR / "parts").glob("*.html"), *(WEB_DIR / "js").glob("*.js")]
    return "\n".join(f.read_text(encoding="utf-8") for f in files if not f.name.startswith("i18n"))


class TestDashboardPage(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_page_is_assembled_from_small_files(self):
        skeleton_lines = (WEB_DIR / "index.html").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(skeleton_lines), 120)

        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("<!-- include:", res.text)
        self.assertIn('x-data="botApp()"', res.text)
        self.assertIn("data:image/svg+xml", res.text)

    def test_page_styles_and_scripts_answer_with_etag_and_304(self):
        for url in ("/", "/static/styles.css", "/static/scripts.js"):
            res1 = self.client.get(url)
            self.assertEqual(res1.status_code, 200, url)
            etag = res1.headers.get("etag")
            self.assertTrue(etag, f"Missing ETag on {url}")

            res2 = self.client.get(url, headers={"If-None-Match": etag})
            self.assertEqual(res2.status_code, 304, f"Expected 304 on {url}")
            self.assertEqual(res2.text, "")
            self.assertEqual(res2.headers.get("etag"), etag)

        res_html = self.client.get("/")
        self.assertEqual(res_html.headers.get("cache-control"), "no-cache")

    def test_bundled_static_links_versioned_and_cached(self):
        html = self.client.get("/").text
        links = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
        # Only styles.css, alpine.min.js, and scripts.js are linked in the HTML
        self.assertEqual(len(links), 3, f"Unexpected links: {links}")
        for url in links:
            self.assertRegex(url, r"\?v=[0-9a-f]{10}$", f"Missing version hash on {url}")
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200, url)
            self.assertIn("immutable", res.headers.get("cache-control", ""))

        # Local fonts referenced in styles.css also load with immutable caching
        styles = self.client.get("/static/styles.css").text
        font_urls = re.findall(r"url\((/static/vendor/fonts/[^)]+)\)", styles)
        self.assertGreaterEqual(len(font_urls), 5)
        for furl in font_urls:
            self.assertRegex(furl, r"\?v=[0-9a-f]{10}$")
            fres = self.client.get(furl)
            self.assertEqual(fres.status_code, 200, furl)
            self.assertIn("immutable", fres.headers.get("cache-control", ""))

    def test_gzip_compression_enabled(self):
        for url in ("/", "/static/styles.css", "/static/scripts.js"):
            res = self.client.get(url, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers.get("content-encoding"), "gzip", url)

    def test_every_text_exists_in_both_languages_and_is_used(self):
        texts = _texts()
        lines = _text_files().splitlines()
        self.assertEqual(len(texts), sum(line.startswith("  ") and not line.startswith("  //") for line in lines))
        for name, (english, arabic) in texts.items():
            self.assertTrue(english and arabic, name)
            words = [set(re.findall(r"\{\w+\}", text)) for text in (english, arabic)]
            self.assertEqual(words[0], words[1], f"{name} does not have the same values in both languages")

        code = _page_and_scripts()
        used = set(re.findall(r"\bt\('([\w-]+)'[,)]", code))
        groups = set(re.findall(r"\bt\(['`](\w+_)", code))  # t('page_' + page.key)
        self.assertEqual(used - set(texts), set(), "used, but not written in the i18n files")
        in_a_group = {name for name in texts if any(name.startswith(group) for group in groups)}
        self.assertEqual(set(texts) - used - in_a_group, set(), "never used")

    def test_every_icon_exists_and_is_used(self):
        code = _page_and_scripts()
        drawn = set(re.findall(r'<symbol id="i-(\w+)"', code))
        used = set(re.findall(r"#i-(\w+)|icon: '(\w+)'|\['(?:good|wait|bad)', '(\w+)'\]", code))
        self.assertEqual({name for names in used for name in names if name} - drawn, set(), "used, but not drawn")
        self.assertEqual({name for name in drawn if not re.search(rf"#i-{name}\b|'{name}'", code)}, set(), "never used")

    def test_every_command_named_on_the_page_exists(self):
        """A text like "reply with -save" has to name a word that the bot understands."""
        words = {word for texts in _texts().values() for text in texts for word in re.findall(r"(?<![\w-])-([^\W\d_]+)", text)}
        self.assertGreater(len(words), 8)
        known = {word.lstrip("-").split()[0] for command in BUILTIN_COMMANDS_REGISTRY.values() for word in command.default_triggers}
        known |= {"ban", "unban", "حظر", "فك"}
        self.assertEqual(words - known, set())

    def test_a_grey_button_has_a_yes_or_no_answer(self):
        """Alpine reads :disabled="a.b" as "grey" when a.b was never set. isBusy('name') and "!" are always yes or no."""
        for rule in re.findall(r':disabled="([^"]+)"', _page_and_scripts()):
            for part in re.sub(r"\([^()]*\)", "()", rule).split(" || "):
                self.assertRegex(part, r"^(isBusy\(|!|step\.done$|isTabMuted$|commandForm\.match_type === )", rule)

    def test_no_external_urls_in_any_web_file(self):
        # Only a plain link the user clicks to create a free Gemini key; the page loads nothing from it.
        allowed_links = {"https://aistudio.google.com/apikey"}
        url_re = re.compile(r"https?://[^\s'\"<>`)]+")
        bad = []
        for p in sorted(WEB_DIR.rglob("*")):
            if not p.is_file() or p.suffix not in {".html", ".js", ".css", ".md", ".txt"}:
                continue
            if p.name == "alpine.min.js":
                continue
            txt = p.read_text(encoding="utf-8")
            for u in url_re.findall(txt):
                if u in allowed_links:
                    continue
                host = (urlparse(u).hostname or "").lower()
                if not (host == "example.com" or host.endswith(".example.com") or host == "w3.org" or host.endswith(".w3.org")):
                    bad.append((p.relative_to(WEB_DIR).as_posix(), u))
        self.assertEqual(bad, [], f"External URLs found in web files: {bad}")

    def test_no_personal_data_in_any_web_file(self):
        """No phone number (made-up ones start with 1555), no address of a server, no home folder."""
        forbidden = re.compile(
            r"(?<![\w.])(?!1555|20\d\d-)\d(?:[ -]?\d){9,14}(?![\w.])"
            r"|(?<![\d.])(?!127\.0\.0\.1|0\.0\.0\.0)\d{1,3}(?:\.\d{1,3}){3}(?![\d.])"
            r"|/home/\w+|[a-z]:[\\/]users[\\/]",
            re.IGNORECASE,
        )
        hits = []
        for p in sorted(WEB_DIR.rglob("*")):
            if not p.is_file() or p.suffix not in {".html", ".js", ".css", ".md", ".txt"}:
                continue
            if p.name == "alpine.min.js":
                continue
            txt = p.read_text(encoding="utf-8")
            found = forbidden.findall(txt)
            if found:
                hits.append((p.relative_to(WEB_DIR).as_posix(), found))
        self.assertEqual(hits, [], f"Personal strings found in web files: {hits}")


if __name__ == "__main__":
    unittest.main()
