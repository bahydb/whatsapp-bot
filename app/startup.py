"""
What the bot does when it starts, and the jobs it repeats in the background.

Several copies ("workers") of the bot run at the same time. Only one of them, the leader, asks
WhatsApp for lists and keeps the logins alive. It saves what it learns for the other workers.
"""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from typing import Awaitable, Callable

from fastapi import FastAPI

from app import whatsapp
from app.core.config import WAHA_SESSION, WAHA_WEBHOOK_URL
from app.core.locks import KEEPALIVE_LEADER_LOCK_PATH, CrossProcessFileLock
from app.database import back_up_database, get_db, get_setting, init_db, seed_known_groups, set_setting

logger = logging.getLogger("startup")

MINUTE = 60


async def _repeat(job: Callable[[], Awaitable], every: float, after: float = 0) -> None:
    """Runs a job again and again. After a failure it tries again soon: WAHA needs longer to start than the bot."""
    await asyncio.sleep(after)
    retry = 5
    while True:
        try:
            await job()
            pause, retry = every, 5
        except Exception as e:
            pause, retry = retry, min(retry * 2, MINUTE)
            logger.warning("%s failed, next try in %d seconds: %s", job.__name__, pause, e)
        await asyncio.sleep(pause)


async def learn_hidden_ids() -> None:
    """Every worker: reads what the leader has found out."""
    whatsapp.load_hidden_ids()
    await whatsapp.get_admin_identity(WAHA_SESSION, force_refresh=True)


async def connect_webhook() -> None:
    """Leader: makes sure that WAHA sends new messages to us."""
    await whatsapp.connect_webhook(WAHA_WEBHOOK_URL, WAHA_SESSION)


async def _remember_groups() -> None:
    groups = await whatsapp.get_groups_membership(WAHA_SESSION, force_refresh=True)
    seed_known_groups(list(groups["group_names"].items()))


async def read_contacts_and_groups() -> None:
    """Leader: learns the hidden ids of all contacts, and which groups the bot is already in."""
    phone = (await whatsapp.get_bot_identity(WAHA_SESSION, force_refresh=True))["phone"]
    if not phone:
        raise ConnectionError("WhatsApp is not connected yet")
    await whatsapp.prime_contact_cache(WAHA_SESSION)
    await _remember_groups()
    if get_setting("groups_read_for") != phone:  # a new number: WhatsApp may still be loading its older groups
        await asyncio.sleep(MINUTE)
        await _remember_groups()
        set_setting("groups_read_for", phone)  # from now on an unknown group is a new group


async def save_a_copy() -> None:
    """Leader: one copy of the database for every day."""
    copy = await asyncio.to_thread(back_up_database)
    if copy:
        logger.info("Saved a copy of the database: %s", copy.name)


async def keep_youtube_login() -> None:
    """Leader: renews the YouTube login every 12 hours. This only looks if it is time."""
    from app.features.downloads.youtube_login import refresh_when_due

    result = await asyncio.to_thread(refresh_when_due)
    if result:
        logger.info("YouTube login: %s", result)


async def keep_instagram_login() -> None:
    """Leader: visits Instagram, so its login does not expire."""
    from app.features.downloads.instagram_login import refresh_instagram_cookies

    logger.info("Instagram login: %s", await asyncio.to_thread(refresh_instagram_cookies))


async def forget_old_texts() -> None:
    """Leader: the texts of voice notes and summaries are kept for two hours only."""
    from app.features.transcription.shared_cache import forget_old

    await asyncio.to_thread(forget_old)


async def send_scheduled_messages() -> None:
    """Leader: sends scheduled messages whose time has come."""
    from app.features.scheduled_messages.sender import send_due_messages

    await send_due_messages()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI runs the part before "yield" at the start and the rest at the end."""
    init_db()
    keep_open = get_db()  # opening and closing the database is faster while somebody else has it open
    jobs = [_repeat(learn_hidden_ids, every=MINUTE)]
    leader = CrossProcessFileLock(KEEPALIVE_LEADER_LOCK_PATH)
    is_leader = leader.try_acquire()
    if is_leader:
        jobs += [
            _repeat(connect_webhook, every=15 * MINUTE, after=2),  # the web server has to be ready first
            _repeat(read_contacts_and_groups, every=15 * MINUTE, after=4),
            _repeat(send_scheduled_messages, every=20, after=10),
            _repeat(keep_youtube_login, every=10 * MINUTE, after=10),
            _repeat(keep_instagram_login, every=180 * MINUTE, after=30),
            _repeat(save_a_copy, every=60 * MINUTE, after=MINUTE),
            _repeat(forget_old_texts, every=10 * MINUTE, after=MINUTE),
        ]
    tasks = [asyncio.create_task(job) for job in jobs]
    yield
    for task in tasks:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    if is_leader:
        leader.release()
    keep_open.close()
    await whatsapp.close_http_client()
