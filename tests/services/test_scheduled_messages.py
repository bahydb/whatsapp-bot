"""Tests for scheduled messages: time math, claiming/sending, file kinds, API validation and media guard."""

import asyncio
import hashlib
import io
import time
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import whatsapp
from app.core.config import TIMEZONE
from app.database import claim_group_alert, db_session, record_group_leave
from app.features.media_storage import library
from app.features.scheduled_messages import sender, store
from app.features.scheduled_messages.times import next_time
from app.main import app
from tests.flows.harness import GROUP, OWNER

TEST_USER, TEST_PASS = "admin", "sched-pass-1234"
GROUP_TWO = "120363000500000002@g.us"
PHONE_CHAT = "15550100100@c.us"


def _dt(year, month, day, hour=0, minute=0, second=0) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=TIMEZONE)


def _hash_password(password: str, salt: str = "00112233445566778899aabbccddeeff") -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100000).hex()
    return f"{salt}:{digest}"


def _tiny_image(fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (12, 12), (111, 78, 55, 255)).save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture
def authed(bot):
    bot.set(admin_username=TEST_USER, admin_password_hash=_hash_password(TEST_PASS))
    client = TestClient(app, raise_server_exceptions=False)
    assert client.post("/api/settings/login", json={"username": TEST_USER, "password": TEST_PASS}).status_code == 200
    return client


@pytest.fixture(autouse=True)
def fast_pause(monkeypatch):
    monkeypatch.setattr(sender, "CHAT_PAUSE_SECONDS", (0, 0))


# ------------------------------------------------------------------ next_time()


def test_next_time_once_future_same_minute_and_past():
    row = {"repeat": "once", "date": "2026-06-15", "time": "12:00"}
    assert next_time(row, _dt(2026, 6, 15, 11, 59, 59)) == _dt(2026, 6, 15, 12, 0)
    assert next_time(row, _dt(2026, 6, 15, 12, 0, 0)) is None  # same minute: must be strictly after now
    assert next_time(row, _dt(2026, 6, 15, 12, 0, 30)) is None
    assert next_time(row, _dt(2026, 6, 16, 8, 0, 0)) is None


def test_next_time_daily_same_minute_and_year_change():
    row = {"repeat": "daily", "time": "12:00"}
    assert next_time(row, _dt(2026, 5, 1, 11, 59, 59)) == _dt(2026, 5, 1, 12, 0)
    assert next_time(row, _dt(2026, 5, 1, 12, 0, 0)) == _dt(2026, 5, 2, 12, 0)
    assert next_time(row, _dt(2026, 12, 31, 12, 0, 0)) == _dt(2027, 1, 1, 12, 0)


def test_next_time_weekly_friday_and_same_minute():
    # 2026-05-01 is a Friday (weekday 4)
    row = {"repeat": "weekly", "weekday": 4, "time": "12:00"}
    assert next_time(row, _dt(2026, 5, 1, 11, 59, 59)) == _dt(2026, 5, 1, 12, 0)
    assert next_time(row, _dt(2026, 5, 1, 12, 0, 0)) == _dt(2026, 5, 8, 12, 0)
    assert next_time(row, _dt(2026, 5, 2, 9, 0, 0)) == _dt(2026, 5, 8, 12, 0)


def test_next_time_monthly_short_month_and_year_change():
    row = {"repeat": "monthly", "day_of_month": 31, "time": "09:30"}
    # After Jan 31 -> Feb 28 (non-leap 2026)
    assert next_time(row, _dt(2026, 1, 31, 9, 30, 0)) == _dt(2026, 2, 28, 9, 30)
    # After Feb 28 -> Mar 31
    assert next_time(row, _dt(2026, 2, 28, 9, 30, 0)) == _dt(2026, 3, 31, 9, 30)
    # In leap year 2028 -> Feb 29
    assert next_time(row, _dt(2028, 2, 1, 0, 0, 0)) == _dt(2028, 2, 29, 9, 30)
    # Year rollover Dec -> Jan
    assert next_time(row, _dt(2026, 12, 31, 9, 30, 0)) == _dt(2027, 1, 31, 9, 30)


def test_next_time_yearly_leap_day_and_year_change():
    leap_row = {"repeat": "yearly", "date": "2024-02-29", "time": "08:00"}
    # Non-leap year clamps 29 Feb -> 28 Feb
    assert next_time(leap_row, _dt(2025, 1, 1, 0, 0, 0)) == _dt(2025, 2, 28, 8, 0)
    # Same minute on Feb 28 advances to next year
    assert next_time(leap_row, _dt(2025, 2, 28, 8, 0, 0)) == _dt(2026, 2, 28, 8, 0)
    # Leap year 2028 uses Feb 29
    assert next_time(leap_row, _dt(2028, 1, 1, 0, 0, 0)) == _dt(2028, 2, 29, 8, 0)

    new_year = {"repeat": "yearly", "date": "2026-01-01", "time": "00:00"}
    assert next_time(new_year, _dt(2026, 1, 1, 0, 0, 0)) == _dt(2027, 1, 1, 0, 0)


# ------------------------------------------------------------------ sender.send_due_messages()


def _insert_row(**overrides) -> int:
    now = _dt(2026, 6, 15, 12, 0)
    row = {
        "name": "Test",
        "repeat": "daily",
        "time": "12:00",
        "weekday": None,
        "day_of_month": None,
        "date": "",
        "chats": [GROUP],
        "text": "Hello scheduled",
        "media_id": None,
        "is_active": 1,
        "next_at": int(now.timestamp()),
    }
    row.update(overrides)
    return store.create_message(row)


def test_claim_only_once_under_concurrent_calls(bot):
    due_at = _dt(2026, 6, 15, 12, 0)
    row_id = _insert_row(repeat="once", date="2026-06-15", time="12:00", chats=[GROUP, PHONE_CHAT], next_at=int(due_at.timestamp()))

    sent_calls = []

    async def fake_send_text(chat_id, text, **kwargs):
        await asyncio.sleep(0.02)
        sent_calls.append((chat_id, text))
        return {"status_code": 200, "data": {}}

    async def run_both():
        with (
            patch.object(whatsapp, "get_sessions", AsyncMock(return_value={"online": True, "status": "WORKING"})),
            patch.object(whatsapp, "send_text", side_effect=fake_send_text),
        ):
            return await asyncio.gather(
                sender.send_due_messages(due_at + timedelta(seconds=5)),
                sender.send_due_messages(due_at + timedelta(seconds=5)),
            )

    counts = asyncio.run(run_both())
    assert sorted(counts) == [0, 1]
    assert sent_calls == [(GROUP, "Hello scheduled"), (PHONE_CHAT, "Hello scheduled")]
    saved = store.get_message(row_id)
    assert saved["is_active"] == 0
    assert saved["next_at"] is None
    assert saved["last_result"] == {"status": "sent", "sent": 2, "failed": []}
    assert saved["last_sent_at"] == int((due_at + timedelta(seconds=5)).timestamp())


def test_late_message_over_60_minutes_is_missed_and_not_sent(bot):
    due_at = _dt(2026, 6, 15, 12, 0)
    daily_id = _insert_row(repeat="daily", time="12:00", next_at=int(due_at.timestamp()))
    once_id = _insert_row(repeat="once", date="2026-06-15", time="12:00", next_at=int(due_at.timestamp()))

    send_mock = AsyncMock(return_value={"status_code": 200, "data": {}})
    late_now = due_at + timedelta(minutes=61)
    with (
        patch.object(whatsapp, "get_sessions", AsyncMock(return_value={"online": True, "status": "WORKING"})),
        patch.object(whatsapp, "send_text", send_mock),
    ):
        processed = asyncio.run(sender.send_due_messages(late_now))

    assert processed == 2
    assert send_mock.await_count == 0
    daily = store.get_message(daily_id)
    assert daily["is_active"] == 1
    assert daily["next_at"] == int(_dt(2026, 6, 16, 12, 0).timestamp())
    assert daily["last_result"] == {"status": "missed"}

    once = store.get_message(once_id)
    assert once["is_active"] == 0
    assert once["next_at"] is None
    assert once["last_result"] == {"status": "missed"}


def test_bot_off_or_whatsapp_away_does_not_claim(bot):
    due_at = _dt(2026, 6, 15, 12, 0)
    row_id = _insert_row(next_at=int(due_at.timestamp()))

    # Bot switched off
    bot.set(bot_enabled="0")
    sessions_mock = AsyncMock(return_value={"online": True, "status": "WORKING"})
    with patch.object(whatsapp, "get_sessions", sessions_mock):
        assert asyncio.run(sender.send_due_messages(due_at + timedelta(seconds=10))) == 0
    assert sessions_mock.await_count == 0
    assert store.get_message(row_id)["next_at"] == int(due_at.timestamp())

    # Bot on, WhatsApp stopped
    bot.set(bot_enabled="1")
    with patch.object(whatsapp, "get_sessions", AsyncMock(return_value={"online": True, "status": "STOPPED"})):
        assert asyncio.run(sender.send_due_messages(due_at + timedelta(seconds=10))) == 0
    assert store.get_message(row_id)["next_at"] == int(due_at.timestamp())


def test_one_failing_chat_does_not_stop_others(bot):
    due_at = _dt(2026, 6, 15, 12, 0)
    row_id = _insert_row(chats=[GROUP, GROUP_TWO, PHONE_CHAT], text="Opt A\n---\nOpt B", next_at=int(due_at.timestamp()))

    async def flaky_send(chat_id, text, **kwargs):
        assert text in ("Opt A", "Opt B")
        if chat_id == GROUP_TWO:
            return {"status_code": 500, "data": {"error": "failed"}}
        return {"status_code": 200, "data": {}}

    with (
        patch.object(whatsapp, "get_sessions", AsyncMock(return_value={"online": True, "status": "WORKING"})),
        patch.object(whatsapp, "send_text", side_effect=flaky_send),
    ):
        assert asyncio.run(sender.send_due_messages(due_at + timedelta(seconds=10))) == 1

    saved = store.get_message(row_id)
    assert saved["last_result"] == {"status": "sent", "sent": 2, "failed": [GROUP_TWO]}
    assert saved["next_at"] == int(_dt(2026, 6, 16, 12, 0).timestamp())


def test_a_change_in_the_last_moment_counts(bot):
    """The first message is still being sent when the owner changes the second one, and deletes the third."""
    due = int(_dt(2026, 6, 15, 12, 0).timestamp())
    _insert_row(text="First", next_at=due)
    second, third = _insert_row(text="Old text", next_at=due), _insert_row(text="Deleted", next_at=due)
    texts = []

    async def send(chat_id, text, **kwargs):
        texts.append(text)
        if text == "First":
            store.update_message(second, {"text": "New text", "chats": [PHONE_CHAT]})
            store.delete_message(third)
        return {"status_code": 201, "data": {}}

    with (
        patch.object(whatsapp, "get_sessions", AsyncMock(return_value={"online": True, "status": "WORKING"})),
        patch.object(whatsapp, "send_text", side_effect=send),
    ):
        asyncio.run(sender.send_due_messages(_dt(2026, 6, 15, 12, 0, 10)))
    assert texts == ["First", "New text"]


def test_broken_row_does_not_stop_other_due_rows(bot):
    due_at = _dt(2026, 6, 15, 12, 0)
    bad_id = _insert_row(repeat="daily", time="12:00", next_at=int(due_at.timestamp()))
    with db_session() as conn:
        conn.execute("UPDATE scheduled_messages SET time = 'noon' WHERE id = ?", (bad_id,))
    good_id = _insert_row(repeat="daily", time="12:00", text="Still works", next_at=int(due_at.timestamp()))

    send_mock = AsyncMock(return_value={"status_code": 200, "data": {}})
    with (
        patch.object(whatsapp, "get_sessions", AsyncMock(return_value={"online": True, "status": "WORKING"})),
        patch.object(whatsapp, "send_text", send_mock),
    ):
        processed = asyncio.run(sender.send_due_messages(due_at + timedelta(seconds=5)))

    assert processed == 1
    assert send_mock.await_count == 1
    assert store.get_message(good_id)["last_result"] == {"status": "sent", "sent": 1, "failed": []}


@pytest.mark.parametrize("name,mime,content,method", [
    ("pic.png", "image/png", _tiny_image("PNG"), "send_image"),
    ("clip.mp4", "video/mp4", b"fake-mp4-bytes", "send_video"),
    ("doc.pdf", "application/pdf", b"%PDF-1.4 fake", "send_file"),
    ("stick.webp", "image/webp", _tiny_image("WEBP"), "send_sticker"),
])
def test_sender_handles_every_file_kind(bot, name, mime, content, method):
    saved_media = library.add_file(content, name, mime)
    due_at = _dt(2026, 6, 15, 12, 0)
    text = "" if method == "send_sticker" else "Caption here"
    row_id = _insert_row(text=text, media_id=saved_media["id"], next_at=int(due_at.timestamp()))

    mock_send = AsyncMock(return_value={"status_code": 200, "data": {}})
    try:
        with (
            patch.object(whatsapp, "get_sessions", AsyncMock(return_value={"online": True, "status": "WORKING"})),
            patch.object(whatsapp, method, mock_send),
        ):
            assert asyncio.run(sender.send_due_messages(due_at + timedelta(seconds=5))) == 1
        assert mock_send.await_count == 1
        assert store.get_message(row_id)["last_result"] == {"status": "sent", "sent": 1, "failed": []}
    finally:
        store.delete_message(row_id)
        library.delete_file(saved_media["id"])


# ------------------------------------------------------------------ API validation, chats, test send & media guard


def test_api_crud_validation_and_refusals(authed):
    future_date = (datetime.now(TIMEZONE) + timedelta(days=5)).strftime("%Y-%m-%d")
    past_date = (datetime.now(TIMEZONE) - timedelta(days=2)).strftime("%Y-%m-%d")
    base = {"repeat": "weekly", "weekday": 4, "time": "12:00", "chats": [GROUP, "+1 555 010 0100"], "text": "Friday note"}

    # Every validation refusal
    bad_payloads = [
        {**base, "repeat": "hourly"},
        {**base, "time": "25:00"},
        {**base, "time": "noon"},
        {**base, "weekday": 7},
        {**base, "weekday": -1},
        {**base, "repeat": "monthly", "day_of_month": 0},
        {**base, "repeat": "monthly", "day_of_month": 32},
        {**base, "repeat": "once", "date": "2026-02-30"},
        {**base, "repeat": "once", "date": past_date},
        {**base, "repeat": "yearly", "date": "not-a-date"},
        {**base, "chats": []},
        {**base, "chats": ["12345"]},
        {**base, "chats": ["not-a-number"]},
        {**base, "chats": ["12345678@lid"]},
        {**base, "chats": [f"1555010{i:04d}" for i in range(51)]},
        {**base, "text": ""},
        {**base, "media_id": 999999},
    ]
    for payload in bad_payloads:
        res = authed.post("/api/scheduled-messages", json=payload)
        assert res.status_code == 400, f"Expected 400 for {payload}, got {res.status_code}: {res.text}"

    # Create valid weekly message
    created = authed.post("/api/scheduled-messages", json=base)
    assert created.status_code == 200
    item = created.json()
    assert item["chats"] == [GROUP, PHONE_CHAT]
    assert item["next_at"] is not None

    # Update to once in the future
    updated = authed.put(f"/api/scheduled-messages/{item['id']}", json={"repeat": "once", "date": future_date, "time": "14:30", "text": "Updated"})
    assert updated.status_code == 200
    assert updated.json()["text"] == "Updated" and updated.json()["repeat"] == "once"

    # Toggle off then on
    assert authed.patch(f"/api/scheduled-messages/{item['id']}/toggle").json()["is_active"] == 0
    assert authed.patch(f"/api/scheduled-messages/{item['id']}/toggle").json()["is_active"] == 1

    # Simulate finished one-time message in the past: toggling back on must refuse with 400
    with db_session() as conn:
        conn.execute(
            "UPDATE scheduled_messages SET is_active = 0, next_at = NULL, date = ? WHERE id = ?",
            (past_date, item["id"]),
        )
    refused = authed.patch(f"/api/scheduled-messages/{item['id']}/toggle")
    assert refused.status_code == 400

    # Delete and 404s
    assert authed.delete(f"/api/scheduled-messages/{item['id']}").status_code == 200
    assert authed.get(f"/api/scheduled-messages/{item['id']}").status_code == 404
    assert authed.delete(f"/api/scheduled-messages/{item['id']}").status_code == 404


@pytest.mark.parametrize("repeat", [{"repeat": "weekly", "weekday": 0}, {"repeat": "once", "date": "2026-06-15"}])
def test_a_message_that_waits_for_whatsapp_can_be_changed_without_losing_its_turn(authed, repeat):
    waiting = _insert_row(**repeat)
    due = store.get_message(waiting)["next_at"]
    same_time = {**repeat, "time": "12:00", "is_active": 1}
    changed = authed.put(f"/api/scheduled-messages/{waiting}", json={**same_time, "text": "New text"}).json()
    assert (changed["text"], changed["next_at"], changed["is_active"]) == ("New text", due, 1)
    # Sent while the owner was typing: saving must not send it a second time.
    row = store.get_message(waiting)
    assert store.claim_due(waiting, due, None, deactivate=True)
    with patch("app.dashboard.api.scheduled_messages._find", side_effect=[row, store.get_message(waiting)]):
        authed.put(f"/api/scheduled-messages/{waiting}", json={**same_time, "text": "Newer text"})
    assert (store.get_message(waiting)["next_at"], store.get_message(waiting)["is_active"]) == (None, 0)


def test_a_new_time_for_a_waiting_message_counts(authed):
    waiting = _insert_row(repeat="daily")
    changed = authed.put(f"/api/scheduled-messages/{waiting}", json={"time": "13:00"}).json()
    assert changed["next_at"] > time.time()


def test_api_chats_live_and_fallback_to_group_alerts(authed, monkeypatch):
    # Live WhatsApp answer: sorted by name
    bot_id, other = "966500000001@c.us", "966500000002@c.us"
    me = AsyncMock(return_value={"id": bot_id, "phone": "966500000001", "lid": "100000000000001@lid"})
    monkeypatch.setattr(whatsapp, "get_bot_identity", me)
    live = {
        "group_names": {GROUP_TWO: "Zebra Group", GROUP: "Alpha Group"},
        "group_participants": {GROUP: [other, bot_id], GROUP_TWO: [other]},
    }
    with patch.object(whatsapp, "get_groups_membership", AsyncMock(return_value=live)):
        res = authed.get("/api/scheduled-messages/chats")
    assert res.status_code == 200
    assert res.json() == [
        {"id": GROUP, "name": "Alpha Group", "left": False},
        {"id": GROUP_TWO, "name": "Zebra Group", "left": True},
    ]

    # A group without a name comes last
    nameless = {"group_names": {GROUP: GROUP, GROUP_TWO: "Zebra Group"}, "group_participants": {}}
    with patch.object(whatsapp, "get_groups_membership", AsyncMock(return_value=nameless)):
        chats = authed.get("/api/scheduled-messages/chats").json()
    assert chats == [{"id": GROUP_TWO, "name": "Zebra Group", "left": False}, {"id": GROUP, "name": "", "left": False}]

    # Fallback when WhatsApp fails: only active rows from group_alerts, sorted by name
    with db_session() as conn:
        conn.execute("DELETE FROM group_alerts")
    claim_group_alert(GROUP_TWO, "Beta Team")
    claim_group_alert(GROUP, "Alpha Team")
    claim_group_alert("120363000500000003@g.us", "Left Group")
    record_group_leave("120363000500000003@g.us")
    with patch.object(whatsapp, "get_groups_membership", AsyncMock(return_value={"group_names": {}})):
        fallback = authed.get("/api/scheduled-messages/chats")
    assert fallback.status_code == 200
    assert fallback.json() == [
        {"id": GROUP, "name": "Alpha Team", "left": False},
        {"id": GROUP_TWO, "name": "Beta Team", "left": False},
    ]


@pytest.mark.parametrize("bot, people, is_out", [
    ({"id": "966500000001:7@c.us", "lid": ""}, ["966500000001@c.us"], False),
    ({"id": "966500000001@c.us", "lid": ""}, ["966500000001@s.whatsapp.net"], False),
    ({"id": "966500000001@c.us", "lid": "100000000000001@lid"}, ["100000000000001@lid"], False),
    ({"id": "966500000001@c.us", "lid": "100000000000001@lid"}, ["100000000000009@lid"], True),
    ({"id": "966500000001@c.us", "lid": ""}, ["100000000000009@lid"], False),  # could be the bot
    ({"id": "966500000001@c.us", "lid": ""}, ["966500000002@c.us"], True),
    ({"id": "966500000001@c.us", "lid": ""}, [], False),  # WhatsApp has not read the members yet
    ({"id": "", "lid": ""}, ["966500000002@c.us"], False),  # WhatsApp is still starting
])
def test_a_group_is_only_left_when_that_is_certain(monkeypatch, bot, people, is_out):
    monkeypatch.setattr(whatsapp, "get_bot_identity", AsyncMock(return_value=bot))
    assert asyncio.run(whatsapp.get_groups_without_bot({GROUP: people})) == ({GROUP} if is_out else set())


def test_api_test_send_to_owner(authed, bot):
    created = authed.post("/api/scheduled-messages", json={
        "repeat": "daily", "time": "12:00", "chats": [GROUP], "text": "Test ping",
    }).json()

    bot.set(admin_phone_number="")
    assert authed.post(f"/api/scheduled-messages/{created['id']}/test").status_code == 400

    bot.set(admin_phone_number=OWNER.phone)
    send_mock = AsyncMock(return_value={"status_code": 200, "data": {}})
    with patch.object(whatsapp, "send_text", send_mock):
        res = authed.post(f"/api/scheduled-messages/{created['id']}/test")
    assert res.status_code == 200
    assert res.json()["recipient"] == f"{OWNER.phone}@c.us"
    send_mock.assert_awaited_once()


def test_media_in_use_by_scheduled_message_cannot_be_deleted(authed):
    up = authed.post("/api/media/upload", files={"file": ("flyer.png", _tiny_image(), "image/png")})
    assert up.status_code == 200
    media_id = up.json()["id"]
    try:
        sched = authed.post("/api/scheduled-messages", json={
            "name": "Weekly flyer", "repeat": "weekly", "weekday": 4, "time": "12:00",
            "chats": [PHONE_CHAT], "text": "", "media_id": media_id,
        })
        assert sched.status_code == 200
        sched_id = sched.json()["id"]

        media_item = next(m for m in authed.get("/api/media").json() if m["id"] == media_id)
        assert media_item["used_in_commands"] == 1

        refused = authed.delete(f"/api/media/{media_id}")
        assert refused.status_code == 400
        assert "scheduled messages" in refused.json()["detail"].lower()

        assert authed.delete(f"/api/scheduled-messages/{sched_id}").status_code == 200
    finally:
        deleted = authed.delete(f"/api/media/{media_id}")
    assert deleted.status_code == 200
