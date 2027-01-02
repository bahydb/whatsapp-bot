---
title: For developers
lead: Run the bot without Docker, find your way around the code, and run the tests.
---
The bot is written in Python with FastAPI and SQLite. The dashboard uses Alpine.js and plain CSS, so there is nothing to build. WhatsApp is reached through [WAHA](https://waha.devlike.pro/).

## Run it without Docker

You need Python 3.12 or newer, `ffmpeg` and `ffprobe` on your PATH, and Docker for WAHA.

1. Install the packages:

   ```bash
   pip install -r requirements.txt
   ```

2. Make `.env` [as in the installation](install.md#2-make-your-settings-file) and set these too:

   ```ini
   WAHA_URL=http://127.0.0.1:3000
   WAHA_WEBHOOK_URL=http://host.docker.internal:8080/webhook
   ```

   The second one is where WAHA sends new messages. On Linux, write the address of your computer in the Docker network instead of `host.docker.internal`, usually `172.17.0.1`.

3. Start WAHA, then the bot:

   ```bash
   docker compose up -d waha
   python run_server.py
   ```

Two things the Docker image already has:

- To remove backgrounds, put [isnet-general-use.onnx](https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx) (179 MB) into a folder named `models` next to `run_server.py`.
- If YouTube downloads fail, install [Deno](https://deno.com/). The downloader needs it for YouTube.

## Where things are

| Folder | What is in it |
|---|---|
| `app/core` | Settings, login check, reading commands, phone numbers |
| `app/bot_texts` | The words of the built-in commands and every text the bot writes |
| `app/database` | Tables and settings |
| `app/messages` | Takes every new message to the right feature |
| `app/whatsapp` | Everything that talks to WAHA |
| `app/dashboard` | The dashboard: `api/` for the server, `web/` for the page |
| `app/features` | One folder for each feature |
| `docker` | The small browser for the YouTube login |
| `scripts` | New password, patch for WAHA, test for voice to text |
| `tests` | The tests |
| `docs` | This guide |

## Run the tests

They use their own database, so your data is not changed.

```bash
pip install pytest
python -m pytest -q
```

## Change this guide

Every page is a Markdown file in `docs`. GitHub builds the website by itself when a change reaches the branch `main`.
