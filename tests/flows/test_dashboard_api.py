"""Dashboard HTTP API tests using FastAPI's TestClient."""

import hashlib
import io

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from PIL import Image

from app.core.auth import require_auth
from app.core.config import TIMEZONE
from app.features.downloads import instagram_login
from app.main import app
from tests.flows.harness import MEMBER, OWNER

TEST_USER, TEST_PASS = "admin", "test-pass-1234"
PUBLIC_API_ROUTES = {
    "/api/login", "/api/settings/login", "/api/settings/logout",
    "/api/settings/auth-check", "/api/notify/new-ticket",
}


def _hash_password(password: str, salt: str = "00112233445566778899aabbccddeeff") -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100000).hex()
    return f"{salt}:{digest}"


def _tiny_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (8, 8), (30, 144, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def client(bot):
    bot.set(admin_username=TEST_USER, admin_password_hash=_hash_password(TEST_PASS))
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def authed(client):
    assert client.post("/api/settings/login", json={"username": TEST_USER, "password": TEST_PASS}).status_code == 200
    return client


def test_login_wrong_password_and_logout(client):
    assert client.get("/api/settings/auth-check").json() == {"authenticated": False}
    assert client.post("/api/settings/login", json={"username": TEST_USER, "password": "wrong"}).status_code == 401
    assert client.post("/api/settings/login", json={"username": "nobody", "password": TEST_PASS}).status_code == 401
    assert client.post("/api/settings/login", json={"username": TEST_USER, "password": TEST_PASS}).status_code == 200
    assert client.get("/api/settings/auth-check").json() == {"authenticated": True, "username": TEST_USER}
    assert client.post("/api/settings/logout").status_code == 200
    assert client.get("/api/settings/auth-check").json() == {"authenticated": False}
    assert client.get("/api/commands").status_code == 401
    assert client.post("/api/login", json={"username": TEST_USER, "password": TEST_PASS}).status_code == 200


def test_protected_api_routes_refuse_unauthenticated_visitors(client):
    missing = [
        (sorted(r.methods), r.path) for r in app.routes
        if isinstance(r, APIRoute) and r.path.startswith("/api")
        and r.path not in PUBLIC_API_ROUTES and r.path != "/api/status"
        and require_auth not in [d.call for d in r.dependant.dependencies]
    ]
    assert missing == []
    for method, path in [
        ("GET", "/api/commands"), ("POST", "/api/commands"), ("GET", "/api/media"),
        ("GET", "/api/blacklist"), ("GET", "/api/settings"), ("GET", "/api/bot-messages"),
        ("GET", "/api/waha/status"), ("POST", "/api/notify/new-ticket"),
    ]:
        assert client.request(method, path).status_code == 401, f"{method} {path} must return 401"


def test_the_public_status_tells_only_whether_the_bot_is_online(client):
    """Docker and the owner's other programs may ask it without a login."""
    answer = client.get("/api/status").json()
    assert set(answer) == {"status", "bot_enabled", "waha", "session", "reply_in_groups"}
    assert set(answer["waha"]) == {"online", "status"}


def test_commands_crud_toggle_and_validation(authed):
    assert authed.post("/api/commands", json={"triggers": "", "match_type": "exact", "response_type": "text"}).status_code == 400
    assert authed.post("/api/commands", json={"triggers": "hi", "match_type": "bad", "response_type": "text"}).status_code == 400
    assert authed.post("/api/commands", json={"triggers": "", "match_type": "every_message", "response_type": "text"}).status_code == 400

    cmd_id = authed.post("/api/commands", json={
        "triggers": "hello", "match_type": "exact", "response_type": "text", "response_text": "hi there",
    }).json()["id"]
    assert [c["id"] for c in authed.get("/api/commands").json()] == [cmd_id]
    assert authed.put(f"/api/commands/{cmd_id}", json={"response_text": "updated", "admin_only": 1, "reply_to_message": 0}).status_code == 200
    row = authed.get(f"/api/commands/{cmd_id}").json()
    assert row["response_text"] == "updated" and row["admin_only"] == 1 and row["reply_to_message"] == 0
    assert authed.patch(f"/api/commands/{cmd_id}/toggle").json() == {"id": cmd_id, "is_active": 0}
    assert authed.patch(f"/api/commands/{cmd_id}/toggle").json() == {"id": cmd_id, "is_active": 1}
    assert authed.delete(f"/api/commands/{cmd_id}").status_code == 200
    assert authed.get(f"/api/commands/{cmd_id}").status_code == 404


def test_create_command_respects_reply_to_message_disabled(authed):
    cmd_id = authed.post("/api/commands", json={
        "triggers": "noreply", "match_type": "exact", "response_type": "text",
        "response_text": "plain", "reply_to_message": 0, "target_quoted": 0,
    }).json()["id"]
    assert authed.get(f"/api/commands/{cmd_id}").json()["reply_to_message"] == 0


def test_media_upload_in_use_guard_and_delete(authed):
    assert authed.post("/api/media/upload", files={"file": ("bad.exe", b"x", "application/octet-stream")}).status_code == 400
    up = authed.post("/api/media/upload", files={"file": ("sample.png", _tiny_png(), "image/png")})
    assert up.status_code == 200
    media_id = up.json()["id"]
    try:
        assert any(m["id"] == media_id for m in authed.get("/api/media").json())
        cmd_id = authed.post("/api/commands", json={"triggers": "pic", "match_type": "exact", "response_type": "image", "media_id": media_id}).json()["id"]
        assert authed.delete(f"/api/media/{media_id}").status_code == 400
        assert authed.delete(f"/api/commands/{cmd_id}").status_code == 200
    finally:
        deleted = authed.delete(f"/api/media/{media_id}")
    assert deleted.status_code == 200 and authed.delete(f"/api/media/{media_id}").status_code == 404


def test_select_owner_protect_sticker_from_media(authed):
    media_id = authed.post("/api/media/upload", files={"file": ("shield.png", _tiny_png(), "image/png")}).json()["id"]
    try:
        res = authed.post("/api/settings/owner-protect-sticker-from-media", json={"media_id": media_id})
        assert res.status_code == 200 and res.json()["has_owner_protect_sticker"] is True
    finally:
        authed.delete(f"/api/media/{media_id}")


def test_blacklist_add_validation_and_delete(authed):
    assert authed.post("/api/blacklist", json={"phone_number": "123"}).status_code == 400
    assert authed.post("/api/blacklist", json={"phone_number": MEMBER.phone, "reason": "spam"}).status_code == 200
    assert authed.delete("/api/blacklist/1").status_code == 200
    assert authed.delete("/api/blacklist/9999").status_code == 404


def test_blacklist_list_returns_added_entries(authed):
    assert authed.post("/api/blacklist", json={"phone_number": MEMBER.phone, "reason": "spam"}).status_code == 200
    res = authed.get("/api/blacklist")
    assert res.status_code == 200 and any(r["phone_number"] == MEMBER.phone for r in res.json())


def test_settings_read_update_validation_and_toggles(authed):
    assert authed.get("/api/settings").json()["admin_username"] == TEST_USER
    assert authed.get("/api/settings").json()["timezone"] == str(TIMEZONE)
    assert authed.post("/api/settings", json={"summary_max_media_seconds": 10, "mention_all_allow_all_members": True}).status_code == 400
    assert authed.get("/api/settings").json()["mention_all_allow_all_members"] is False
    ok = authed.post("/api/settings", json={"mention_all_allow_all_members": True, "summary_max_media_seconds": 600}).json()
    assert ok["mention_all_allow_all_members"] is True and ok["summary_max_media_seconds"] == 600
    assert authed.post("/api/settings/toggle-bot").json()["bot_enabled"] is (not ok["bot_enabled"])
    assert authed.post("/api/settings/toggle-groups").json()["reply_in_groups"] is (not ok["reply_in_groups"])


def test_bot_messages_read_update_silence_and_reset(authed):
    data = authed.get("/api/bot-messages").json()
    assert {"commands", "errors", "system", "section_silence"} <= set(data)
    assert authed.put("/api/bot-messages/messages/err_bot_not_admin", json={"text": "No kick!", "is_silent": True}).json()["item"]["is_silent"] is True
    assert authed.put("/api/bot-messages/messages/no_such_key", json={"text": "x"}).status_code == 404
    assert authed.put("/api/bot-messages/silence-section/error", json={"silent": True}).json()["silent"] is True
    assert authed.put("/api/bot-messages/silence-section/other", json={"silent": True}).status_code == 400
    assert authed.put("/api/bot-messages/commands/kick_member", json={"enabled": False, "triggers": ["-boot"]}).json()["item"]["enabled"] is False
    assert authed.put("/api/bot-messages/commands/no_such_cmd", json={"enabled": False}).status_code == 404
    assert authed.post("/api/bot-messages/reset/err_bot_not_admin").status_code == 200
    assert authed.post("/api/bot-messages/reset/no_such_key").status_code == 404


def _command_item(authed, key):
    return next(c for c in authed.get("/api/bot-messages").json()["commands"] if c["key"] == key)


def test_a_new_password_logs_everybody_else_out(authed):
    account = {"username": TEST_USER, "password": TEST_PASS}
    other = TestClient(app)
    assert other.post("/api/settings/login", json=account).status_code == 200
    change = {"old_password": TEST_PASS, "new_username": "renamed-admin"}
    assert authed.post("/api/settings/change-credentials", json=change).status_code == 200
    assert other.get("/api/commands").status_code == 200  # only the name is new

    assert authed.post("/api/settings/change-credentials", json={**change, "new_password": "new-pass-5678"}).status_code == 200
    assert other.get("/api/commands").status_code == 401
    assert authed.get("/api/commands").status_code == 200  # the browser that changed it stays


def test_valid_credential_change_switches_login(authed):
    res = authed.post("/api/settings/change-credentials", json={
        "old_password": TEST_PASS, "new_username": "renamed-admin", "new_password": "new-pass-5678",
    })
    assert res.status_code == 200 and res.json()["username"] == "renamed-admin"
    assert authed.get("/api/settings").json()["admin_username"] == "renamed-admin"
    assert authed.post("/api/settings/login", json={"username": "renamed-admin", "password": "new-pass-5678"}).status_code == 200
    assert authed.post("/api/settings/login", json={"username": TEST_USER, "password": TEST_PASS}).status_code == 401


def test_rejected_settings_update_saves_nothing(authed):
    before = authed.get("/api/settings").json()["bot_enabled"]
    res = authed.post("/api/settings", json={"bot_enabled": not before, "gemini_max_rpm": 99})
    assert res.status_code == 400
    assert authed.get("/api/settings").json()["bot_enabled"] == before


def test_rejected_credential_change_keeps_old_username_and_password(authed):
    res = authed.post("/api/settings/change-credentials", json={
        "old_password": TEST_PASS, "new_username": "renamed-admin", "new_password": "abc",
    })
    assert res.status_code == 400
    assert authed.get("/api/settings").json()["admin_username"] == TEST_USER
    assert authed.post("/api/settings/login", json={"username": TEST_USER, "password": TEST_PASS}).status_code == 200


def test_rejected_command_update_keeps_enabled_flag(authed):
    assert _command_item(authed, "kick_member")["enabled"] is True
    res = authed.put("/api/bot-messages/commands/kick_member", json={"enabled": False, "triggers": []})
    assert res.status_code == 400
    assert _command_item(authed, "kick_member")["enabled"] is True


def test_update_command_refuses_empty_triggers_for_non_every_message(authed):
    cmd_id = authed.post("/api/commands", json={
        "triggers": "hello", "match_type": "exact", "response_type": "text", "response_text": "hi",
    }).json()["id"]
    res = authed.put(f"/api/commands/{cmd_id}", json={"triggers": ""})
    assert res.status_code == 400
    assert authed.get(f"/api/commands/{cmd_id}").json()["triggers"] == "hello"


def test_settings_summary_toggle_and_group_alert_template_stay_in_sync_with_bot_messages(authed, bot):
    assert authed.put("/api/bot-messages/commands/summarize", json={"enabled": True}).status_code == 200
    assert authed.post("/api/settings", json={"summary_enabled": False}).status_code == 200
    assert authed.get("/api/settings").json()["summary_enabled"] is False
    assert _command_item(authed, "summarize")["enabled"] is False
    assert bot.say("-summarize", sender=MEMBER) == []

    assert authed.put("/api/bot-messages/messages/sys_group_alert", json={"text": "First {group_name}"}).status_code == 200
    assert authed.post("/api/settings", json={"group_alert_template": "Second {group_name}"}).status_code == 200
    assert authed.get("/api/settings").json()["group_alert_template"] == "Second {group_name}"


def test_disabling_transcription_in_settings_stops_transcribe_after_bot_messages_update(authed, bot):
    assert authed.put("/api/bot-messages/commands/voice_transcribe", json={"enabled": True}).status_code == 200
    assert authed.post("/api/settings", json={"transcription_enabled": False}).status_code == 200
    assert authed.get("/api/settings").json()["transcription_enabled"] is False
    assert _command_item(authed, "voice_transcribe")["enabled"] is False
    assert bot.say("-transcribe", sender=MEMBER) == []


def test_updating_template_in_settings_overrides_previous_bot_messages_edit(authed, bot):
    assert authed.put("/api/bot-messages/messages/sys_ban_confirmation", json={"text": "First @{mention}"}).status_code == 200
    assert authed.post("/api/settings", json={"ban_response_template": "Second @{mention}"}).status_code == 200
    assert authed.get("/api/settings").json()["ban_response_template"] == "Second @{mention}"
    assert bot.say("-ban", sender=OWNER, reply_to=MEMBER) == [f"Second @{MEMBER.phone}"]


def test_a_switch_that_an_older_version_saved_still_counts(authed, bot):
    bot.set(transcription_enabled="0")
    assert authed.get("/api/settings").json()["transcription_enabled"] is False
    assert _command_item(authed, "voice_transcribe")["enabled"] is False
    assert bot.say("-transcribe", sender=MEMBER) == []


def test_the_word_on_the_voice_page_is_the_first_word_of_the_command(authed, bot):
    assert authed.post("/api/settings", json={"transcribe_command_trigger": "-writeit"}).json()["transcribe_command_trigger"] == "-writeit"
    assert _command_item(authed, "voice_transcribe")["triggers"] == ["-writeit", "-transcribe", "-text"]
    assert authed.put("/api/bot-messages/commands/voice_transcribe", json={"triggers": ["-read"]}).status_code == 200
    assert authed.get("/api/settings").json()["transcribe_command_trigger"] == "-read"
    assert bot.say("-writeit", sender=MEMBER) == [] and len(bot.say("-read", sender=MEMBER)) == 1


def test_update_command_can_clear_require_bot_mention_explicitly(authed, bot):
    cmd_id = authed.post("/api/commands", json={
        "triggers": "hello", "match_type": "bot_mention",
        "response_type": "text", "response_text": "hi there",
    }).json()["id"]
    res = authed.put(f"/api/commands/{cmd_id}", json={"match_type": "exact", "require_bot_mention": 0})
    assert res.status_code == 200
    assert authed.get(f"/api/commands/{cmd_id}").json()["require_bot_mention"] == 0
    assert bot.say("-hello", sender=MEMBER) == ["hi there"]


def test_changing_match_type_away_from_bot_mention_clears_require_bot_mention(authed, bot):
    cmd_id = authed.post("/api/commands", json={
        "triggers": "hello", "match_type": "bot_mention",
        "response_type": "text", "response_text": "hi there",
    }).json()["id"]
    res = authed.put(f"/api/commands/{cmd_id}", json={"match_type": "exact"})
    assert res.status_code == 200
    assert authed.get(f"/api/commands/{cmd_id}").json()["require_bot_mention"] == 0
    assert bot.say("-hello", sender=MEMBER) == ["hi there"]


def test_the_switch_only_with_bot_stays_when_only_the_words_change(authed, bot):
    command = {"triggers": "hello", "match_type": "exact", "response_type": "text", "response_text": "hi", "require_bot_mention": 1}
    cmd_id = authed.post("/api/commands", json=command).json()["id"]
    assert authed.put(f"/api/commands/{cmd_id}", json={"triggers": "hi there"}).status_code == 200
    assert authed.get(f"/api/commands/{cmd_id}").json()["require_bot_mention"] == 1
    assert authed.put(f"/api/commands/{cmd_id}", json={"triggers": "hello", "require_bot_mention": 0}).status_code == 200
    assert authed.get(f"/api/commands/{cmd_id}").json()["require_bot_mention"] == 0


def test_removing_bot_mention_from_triggers_clears_require_bot_mention(authed, bot):
    cmd_id = authed.post("/api/commands", json={
        "triggers": "(bot mention) hello", "match_type": "exact",
        "response_type": "text", "response_text": "hi there",
    }).json()["id"]
    assert authed.get(f"/api/commands/{cmd_id}").json()["require_bot_mention"] == 1
    res = authed.put(f"/api/commands/{cmd_id}", json={"triggers": "hello"})
    assert res.status_code == 200
    assert authed.get(f"/api/commands/{cmd_id}").json()["require_bot_mention"] == 0
    assert bot.say("-hello", sender=MEMBER) == ["hi there"]


def test_allowed_numbers_without_a_phone_number_are_refused(authed, bot):
    """Such a command could never answer anybody."""
    watch = {"triggers": "*", "match_type": "every_message", "response_type": "text", "response_text": "watched"}
    ping = {"triggers": "hi", "match_type": "exact", "response_type": "text", "response_text": "hello"}
    for command, numbers in ((watch, "not-a-phone"), (watch, ""), (watch, "test 12"), (ping, "---"), (ping, "123")):
        assert authed.post("/api/commands", json={**command, "allowed_numbers": numbers}).status_code == 400

    saved = authed.post("/api/commands", json={**watch, "allowed_numbers": MEMBER.phone})
    assert saved.status_code == 200
    assert authed.put(f"/api/commands/{saved.json()['id']}", json={"allowed_numbers": "---"}).status_code == 400
    assert bot.say("random chat", sender=MEMBER) == ["watched"]
    assert bot.say("random chat", sender=OWNER) == []


def test_a_command_word_needs_more_than_a_dash(authed):
    address = "/api/bot-messages/commands/summarize"
    for words in ([], ["-"], ["---", " "]):
        assert authed.put(address, json={"triggers": words}).status_code == 400
    saved = authed.put(address, json={"triggers": ["—short", "-", "- tldr", "short"]})
    assert saved.json()["item"]["triggers"] == ["-short", "-tldr"]


def test_instagram_login(authed, monkeypatch, tmp_path):
    monkeypatch.setattr(instagram_login, "IG_COOKIES_FILE", tmp_path / "instagram_cookies.txt")
    monkeypatch.setattr(instagram_login, "_ask_for_account", lambda cookies: ("logged_in", "Sami", cookies))
    secret = "1110001%3Asecret%3A1"

    def about():
        settings = authed.get("/api/settings")
        assert "secret" not in settings.text  # the login itself never leaves the server
        return settings.json()["instagram_status"], settings.json()["instagram_account"]

    def ask(what, **body):
        return authed.post(f"/api/settings/instagram/{what}", json=body).json()["status"]

    assert about() == ("guest", "")
    assert ask("log-in", login="hello") == "no_login" and about() == ("guest", "")
    assert ask("log-in", login=secret) == "logged_in" and about() == ("logged_in", "Sami")
    assert ask("check") == "logged_in"
    assert ask("log-out") == "guest" and about() == ("guest", "")


def test_the_dashboard_saves_one_word_with_and_one_without_a_mention(authed, bot):
    command = {"match_type": "exact", "response_type": "text", "response_text": "yes"}
    for words, always in (("hello, (bot mention) secret", 0), ("(bot mention) hey, @bot hi", 1)):
        saved = authed.post("/api/commands", json={**command, "triggers": words}).json()
        assert authed.get(f"/api/commands/{saved['id']}").json()["require_bot_mention"] == always, words
    assert bot.say("hello", sender=MEMBER) == ["yes"]
    assert bot.say("secret", sender=MEMBER) == bot.say("hey", sender=MEMBER) == []
