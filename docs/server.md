---
title: Put it on a server
lead: The bot only answers while its computer is on. A small Linux server is always on, but other people can reach it, so protect it.
---
Install the bot [the same way](install.md) as on your computer. Then do these things.

## Protect the dashboard

**Use HTTPS.** Put a reverse proxy in front of the dashboard: a small web server like Caddy, Nginx or Apache that adds HTTPS and passes requests on to the bot. Then only this proxy should reach the bot:

```ini
BOT_BIND_IP=127.0.0.1
```

**Use a long password.** [Make a random one](install.md#make-a-good-password).

## Protect WAHA

Don't open the port of WAHA to the internet. Keep these two lines in `.env` as they are:

```ini
WAHA_BIND_IP=127.0.0.1
WAHA_PORT=3000
```

To protect WAHA with a key too, write a long random value into `WAHA_API_KEY` and change these:

```ini
WAHA_NO_API_KEY=False
WAHA_DASHBOARD_NO_PASSWORD=False
WHATSAPP_SWAGGER_NO_PASSWORD=False
```

## Keep your files private

`.env` and the folder `data` hold your passwords, keys and WhatsApp login. Don't upload them anywhere.

## Other settings

| Setting in `.env` | What it does |
|---|---|
| `WEB_WORKERS` | How many copies of the bot run at the same time. `2` is enough for most people. Fewer need less memory. |
| `BOT_PORT` | The port of the dashboard, `8080` at the start |
| `MENTION_ALL_WHITELIST` | More numbers that may use `-all` |
| `TICKET_NOTIFY_SECRET` | Switches on the ticket alerts below |

After a change in `.env`, run `docker compose up -d`.

## Alerts from another program

Another program can tell the bot about a new support ticket, and the bot writes to the numbers you choose under **Settings**, then **Ticket alerts**. Set a long random `TICKET_NOTIFY_SECRET` in `.env`. The other program sends `POST /api/notify/new-ticket` with this secret in the header `X-Notify-Secret`. Without a secret this is switched off.
