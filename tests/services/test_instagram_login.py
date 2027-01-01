"""The Instagram login: checking, renewing, losing and changing it. Instagram is replaced by a small pretend website."""

from http.cookiejar import Cookie

import httpx
import pytest

from app import whatsapp
from app.database import get_setting, set_setting
from app.features.downloads import instagram_login as login
from app.whatsapp import sending

GOOD, OTHER, DEAD = "1110001%3Agood%3A1", "2220002%3Aother%3A2", "3330003%3Adead%3A3"


class Reply:
    def __init__(self, status_code, data=None, location="", text=""):
        self.status_code, self.data, self.text = status_code, data, text
        self.headers = {"location": location} if location else {}

    def json(self):
        return self.data


class Instagram:
    """Knows the good logins and does with the cookies of a visitor what the real Instagram does."""

    def __init__(self):
        self.accounts = {GOOD: "Sami", OTHER: "Nora"}
        self.problem = None  # what it answers to everybody instead
        self.asked = []

    def visit(self, session, url):
        sessionid = next((cookie.value for cookie in session.jar if cookie.name == "sessionid"), "")
        self.asked.append((url.removeprefix(login.HOME_PAGE), sessionid))
        if isinstance(self.problem, Exception):
            raise self.problem
        if self.problem:
            return self.problem
        self.give_cookie(session, "csrftoken", f"token-{len(self.asked)}")
        if url == login.HOME_PAGE:
            return Reply(200)
        if sessionid in self.accounts:
            return Reply(200, {"form_data": {"first_name": self.accounts[sessionid]}})
        if sessionid:
            session.jar.clear(".instagram.com", "/", "sessionid")
        return Reply(302, location="https://www.instagram.com/accounts/login/")

    @staticmethod
    def give_cookie(session, name, value):
        session.jar.set_cookie(Cookie(
            0, name, value, None, False, ".instagram.com", True, True, "/", True, True, 1893456000, False, None, None, {},
        ))


@pytest.fixture
def instagram(monkeypatch, tmp_path):
    site = Instagram()

    class Session(login.InstagramSession):
        def __init__(self, cookies, folder):
            super().__init__(cookies, folder)
            self.web = self

        def get(self, url, **options):
            return site.visit(self, url)

    monkeypatch.setattr(login, "InstagramSession", Session)
    monkeypatch.setattr(login, "get_residential_proxy_url", lambda: None)
    monkeypatch.setattr(login, "IG_COOKIES_FILE", tmp_path / "instagram_cookies.txt")
    return site


@pytest.fixture
def owner(monkeypatch):
    """What the owner is told. owner.connected = False: WhatsApp does not work at the moment."""

    class Owner(list):
        connected = True

    told = Owner()

    def tell(text):
        if told.connected:
            told.append(text)
        return told.connected

    monkeypatch.setattr(whatsapp, "tell_owner", tell)
    return told


def saved():
    """The saved cookies as {name: value}."""
    rows = [line.split("\t") for line in login.read_instagram_cookies().splitlines()]
    return {row[5]: row[6] for row in rows if len(row) == 7}


def use(sessionid):
    login.save_instagram_cookies(login.as_cookie_file(sessionid))


def test_a_good_login_is_renewed(instagram, owner):
    use(GOOD)
    assert login.refresh_instagram_cookies() == "logged_in"
    assert saved() == {"sessionid": GOOD, "csrftoken": "token-1"}
    about = login.describe_login()
    assert (about["instagram_status"], about["instagram_account"]) == ("logged_in", "Sami")
    assert about["instagram_checked_at"]
    assert owner == []


def test_when_instagram_ends_the_login_the_bot_is_a_guest_and_the_owner_is_told_once(instagram, owner):
    use(DEAD)
    assert login.refresh_instagram_cookies() == "ended"
    assert [who for _, who in instagram.asked] == [DEAD, DEAD, ""]  # asked twice, then the visit of a guest
    assert "sessionid" not in saved() and "csrftoken" in saved()
    assert login.describe_login()["instagram_status"] == "ended"
    for _ in range(3):
        assert login.refresh_instagram_cookies() == "guest"
    assert len(owner) == 1 and "Instagram login" in owner[0] and "تسجيل الدخول إلى إنستقرام" in owner[0]


def test_the_owner_is_told_as_soon_as_whatsapp_works_again(instagram, owner):
    use(DEAD)
    owner.connected = False
    login.refresh_instagram_cookies()
    owner.connected = True
    login.refresh_instagram_cookies()
    login.refresh_instagram_cookies()
    assert len(owner) == 1


@pytest.mark.parametrize("reply", [
    Reply(302, location="https://www.instagram.com/challenge/?next=/"),
    Reply(302, location="https://www.instagram.com/accounts/suspended/"),
    Reply(400, text='{"message":"checkpoint_required","status":"fail"}'),
])
def test_a_blocked_account_counts_as_ended(instagram, owner, monkeypatch, reply):
    use(GOOD)
    monkeypatch.setattr(login, "_become_guest", lambda: None)
    instagram.problem = reply
    assert login.refresh_instagram_cookies() == "ended"
    assert not login.has_login(login.read_instagram_cookies())
    assert len(owner) == 1


@pytest.mark.parametrize("problem", [Reply(429), Reply(401, text='{"message":"Please wait a few minutes"}'), OSError("no internet")])
def test_nothing_changes_when_instagram_gives_no_clear_answer(instagram, owner, problem):
    use(GOOD)
    instagram.problem = problem
    assert login.refresh_instagram_cookies() == "no_answer"
    assert saved()["sessionid"] == GOOD
    assert login.describe_login()["instagram_status"] == "logged_in"
    assert owner == []


def test_a_lost_login_does_not_come_back_from_the_file(instagram, owner):
    """Instagram ends the login, and the visit as a guest fails."""
    use(DEAD)
    visit, instagram.visit = instagram.visit, None

    def without_home_page(session, url):
        if url == login.HOME_PAGE:
            raise OSError("no internet")
        return visit(session, url)

    instagram.visit = without_home_page
    assert login.refresh_instagram_cookies() == "no_answer"
    assert login.read_instagram_cookies() == "" and not login.IG_COOKIES_FILE.exists()
    instagram.visit = visit
    assert login.refresh_instagram_cookies() == "guest"
    assert len(owner) == 1


def test_log_in_with_a_copied_sessionid(instagram):
    set_setting("instagram_login_ended", "told")
    assert login.log_in("1110001:good:1") == "logged_in"  # copied with ":", Instagram wants "%3A"
    assert saved()["sessionid"] == GOOD
    assert login.describe_login()["instagram_status"] == "logged_in"
    assert get_setting("instagram_login_ended") == ""


def test_a_login_that_does_not_work_is_not_taken_over(instagram):
    use(GOOD)
    assert login.log_in(DEAD) == "ended"
    assert login.log_in("hello there") == "no_login"
    assert login.log_in("csrftoken=abc; mid=def") == "no_login"
    instagram.problem = Reply(500)
    assert login.log_in(OTHER) == "no_answer"
    assert saved()["sessionid"] == GOOD


def test_log_out_forgets_everything(instagram):
    assert login.log_in(GOOD) == "logged_in"
    login.log_out()
    assert login.read_instagram_cookies() == "" and not login.IG_COOKIES_FILE.exists()
    about = login.describe_login()
    assert (about["instagram_status"], about["instagram_account"]) == ("guest", "")


@pytest.mark.parametrize("text", [
    GOOD, f' "{GOOD}" ', f"sessionid={GOOD}", f"Cookie: mid=x; sessionid={GOOD}; csrftoken=y",
    f".instagram.com\tTRUE\t/\tTRUE\t1893456000\tsessionid\t{GOOD}",
    f"# Netscape HTTP Cookie File\n\n#HttpOnly_.instagram.com\tTRUE\t/\tTRUE\t1893456000\tsessionid\t{GOOD}\n",
])
def test_every_form_of_a_login_is_understood(instagram, text):
    assert login.log_in(text) == "logged_in"
    assert saved()["sessionid"] == GOOD


def test_only_real_renewals_are_kept(instagram):
    old, renewed = login.as_cookie_file(f"sessionid={GOOD}; csrftoken=1"), login.as_cookie_file(f"sessionid={GOOD}; csrftoken=2")
    login.save_instagram_cookies(old)
    login.keep_if_renewed(login.as_cookie_file("mid=1234567890; csrftoken=1234567890"), old)  # the login is missing
    assert login.read_instagram_cookies() == old.strip()
    login.keep_if_renewed(renewed.strip(), old.strip())
    assert saved()["csrftoken"] == "2"
    login.keep_if_renewed(old.strip(), old.strip() + "x")  # somebody has saved other cookies in the meantime
    assert saved()["csrftoken"] == "2"


def test_tell_owner(monkeypatch):
    sent = []

    def post(url, headers, json, timeout):
        sent.append((url.rsplit("/", 1)[1], json["chatId"], json["text"]))
        return httpx.Response(201 if "works" in json["text"] else 500)

    monkeypatch.setattr(sending.httpx, "post", post)
    set_setting("admin_phone_number", "")
    assert whatsapp.tell_owner("it works") is False and sent == []
    set_setting("admin_phone_number", "+1 555 000 1111")
    assert whatsapp.tell_owner("it works") is True
    assert whatsapp.tell_owner("not today") is False
    assert sent == [("sendText", "15550001111@c.us", "it works"), ("sendText", "15550001111@c.us", "not today")]

    def fail(*args, **kwargs):
        raise httpx.ConnectError("no WAHA")

    monkeypatch.setattr(sending.httpx, "post", fail)
    assert whatsapp.tell_owner("it works") is False
