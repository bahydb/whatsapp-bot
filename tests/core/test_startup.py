"""What the bot does when it starts: it tries again when WAHA is not ready yet, and learns the older groups of a new number."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app import startup
from app.core.config import WAHA_SESSION, WAHA_WEBHOOK_URL
from app.database import get_setting, is_group_alerted
from tests.flows.harness import BOT, GROUP, GROUP_WITHOUT_ADMIN_BOT


class Stop(Exception):
    pass


def pauses_of(job, count):
    """Repeats a job that belongs in the background, and returns how long it waited each time."""
    waited = []

    async def sleep(seconds):
        waited.append(seconds)
        if len(waited) == count:
            raise Stop

    with patch.object(startup.asyncio, "sleep", sleep), pytest.raises(Stop):
        asyncio.run(startup._repeat(job, every=900, after=2))
    return waited


def test_a_failed_job_is_tried_again_soon():
    job = AsyncMock(__name__="job", side_effect=[ConnectionError("WAHA is still starting")] * 6 + [None, OSError("again"), None])
    assert pauses_of(job, 10) == [2, 5, 10, 20, 40, 60, 60, 900, 5, 900]


def test_the_webhook_gets_the_address_from_the_settings():
    with patch("app.whatsapp.connect_webhook", new=AsyncMock()) as connect:
        asyncio.run(startup.connect_webhook())
    connect.assert_awaited_once_with(WAHA_WEBHOOK_URL, WAHA_SESSION)


def read_groups(bot):
    waited = AsyncMock()
    startup.whatsapp.client._http_client = bot.whatsapp.client()
    with patch.object(startup.asyncio, "sleep", waited):
        asyncio.run(startup.read_contacts_and_groups())
    return waited.await_count


def test_the_groups_of_a_new_number_are_read_twice(bot):
    bot.set(groups_read_for="")
    assert read_groups(bot) == 1  # one pause, and then a second look
    assert get_setting("groups_read_for") == BOT.phone
    assert is_group_alerted(GROUP) and is_group_alerted(GROUP_WITHOUT_ADMIN_BOT)
    assert read_groups(bot) == 0


def test_nothing_is_learned_before_a_phone_is_linked(bot):
    bot.set(groups_read_for="")
    with patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value={"phone": "", "lid": ""})), pytest.raises(ConnectionError):
        read_groups(bot)
    assert get_setting("groups_read_for") == ""
