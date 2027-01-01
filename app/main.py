"""
The web server of the bot. Start it with:  uvicorn app.main:app

It has two parts: the address that WhatsApp (WAHA) calls for every message (app/messages), and
the dashboard (app/dashboard).
"""

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.core.config import ASSETS_DIR, HOST, PORT
from app.dashboard.api import (
    blacklist,
    bot_texts,
    commands,
    login,
    media,
    owner_sticker,
    scheduled_messages,
    settings,
    ticket_alerts,
    transcription_tools,
    video_logins,
    whatsapp_session,
    youtube_browser,
)
from app.dashboard.page import WEB_DIR, DashboardFiles, PrivateFiles, serve_dashboard_page
from app.messages import webhook
from app.startup import lifespan

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

# Without these addresses, strangers cannot read a list of everything the dashboard can do.
app = FastAPI(title="WhatsApp Bot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

# Other websites may report a new ticket (ticket_alerts.py), but they never get the login of the dashboard.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=1000)  # sends texts about five times smaller

for part in (
    webhook, login, settings, owner_sticker, video_logins, youtube_browser, transcription_tools, ticket_alerts,
    whatsapp_session, bot_texts, commands, scheduled_messages, media, blacklist,
):
    app.include_router(part.router)

app.mount("/assets", PrivateFiles(directory=str(ASSETS_DIR)), name="assets")


@app.get("/")
def serve_index(request: Request):
    return serve_dashboard_page(request)


app.mount("/static", DashboardFiles(directory=str(WEB_DIR)), name="static")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=False)
