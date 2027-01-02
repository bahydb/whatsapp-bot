# WhatsApp Bot with an Admin Dashboard

A WhatsApp bot for your own computer or server. It makes stickers, downloads videos, turns voice messages into text and answers with your own commands. You control it from a web page in Arabic or English, on a computer or a phone.

**[Read the guide](https://bahydb.github.io/whatsapp-bot/)**: installation step by step, every feature with pictures, and help when something doesn't work.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/overview-dark.png">
  <img src="docs/pictures/overview-light.png" alt="The first page of the dashboard. The number is made up.">
</picture>

## What it can do

| Feature | Command | In short |
|---|---|---|
| [Stickers](https://bahydb.github.io/whatsapp-bot/stickers.html) | `-sticker` | From photos, GIFs and videos, with sound or without the background |
| [Downloads](https://bahydb.github.io/whatsapp-bot/downloads.html) | `-download` | YouTube Shorts, Instagram, X and TikTok |
| [Voice to text](https://bahydb.github.io/whatsapp-bot/voice-and-summaries.html) | `-transcribe` | Reads voice messages for you, with Google Gemini |
| [Summaries](https://bahydb.github.io/whatsapp-bot/voice-and-summaries.html#summaries) | `-summarize` | A long text, voice message, picture or video in one or two sentences |
| [Your own commands](https://bahydb.github.io/whatsapp-bot/your-commands.html) | your words | When somebody writes this, answer that |
| [Countdowns](https://bahydb.github.io/whatsapp-bot/countdowns.html) | your words | To a game release, payday or the next holidays |
| [Scheduled messages](https://bahydb.github.io/whatsapp-bot/scheduled-messages.html) | | Once, or every day, week, month or year |
| [Groups](https://bahydb.github.io/whatsapp-bot/groups.html) | `-all`, `-kick`, `-delete` | Mention everybody, make mention lists, delete messages, remove members |

Every command also has Arabic words, for example `-ستكرها` and `-حملها`. Here are [all commands](https://bahydb.github.io/whatsapp-bot/commands.html).

## Quick start

You need [Docker](https://www.docker.com/products/docker-desktop/), 2 to 4 GB of free memory, and a phone with a spare WhatsApp number.

```bash
git clone https://github.com/bahydb/whatsapp-bot.git
cd whatsapp-bot
cp .env.example .env
```

Open `.env` and fill in `ADMIN_PASSWORD`, your own `ADMIN_PHONE_NUMBER` and your `TIMEZONE`. Then start the bot:

```bash
docker compose up -d --build
```

Open <http://localhost:8080>, log in as `admin` and scan the QR code with the phone of the bot. Write `ping` to it from another number.

New to this, or on an ARM computer? The [installation guide](https://bahydb.github.io/whatsapp-bot/install.html) explains every step.

> **Warning:** The bot uses [WAHA](https://waha.devlike.pro/), which is not an official WhatsApp program. WhatsApp may block a number that is used by a bot, so don't use your main number.

## Privacy

Everything runs on your own computer or server. Two things go out, and only when somebody uses them: voice to text, summaries and the translation of X posts go to Google Gemini with your own key, and downloads open the link at the video site. [More about privacy](https://bahydb.github.io/whatsapp-bot/privacy.html)

## For developers

Python, FastAPI, SQLite, and a dashboard without a build step. [How the code is organised, how to run it without Docker, and the tests](https://bahydb.github.io/whatsapp-bot/developers.html)

## Licence

[MIT](LICENSE): you may use, change and share this code. Keep the licence file with it. It comes without any guarantee. The fonts and Alpine.js have their own licences next to them.
