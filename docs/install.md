---
title: Install the bot
lead: Seven steps, from an empty computer to the first answer. You don't need to know how to program.
---
## 1. Get Docker and the files

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) on Windows or Mac, or [Docker with the Compose plugin](https://docs.docker.com/engine/install/) on Linux. Start it, and keep it running.
2. Open a terminal, the window where you type commands. On Windows use **PowerShell**.
3. Download the project and go into its folder:

```bash
git clone {{ site.github.clone_url | default: "https://github.com/<owner>/whatsapp-bot.git" }}
cd whatsapp-bot
```

No `git`? On the GitHub page click **Code**, then **Download ZIP**. Unpack it and open the terminal in that folder.

## 2. Make your settings file

The file `.env` holds your private settings. Copy the example to make it.

On Windows:

```powershell
Copy-Item .env.example .env
```

On Linux or Mac:

```bash
cp .env.example .env
```

Open `.env` in a simple text editor, for example Notepad, and fill in:

| Setting | What to write |
|---|---|
| `ADMIN_PASSWORD` | A long password for the dashboard. If you leave it empty, the bot makes one by itself (see step 4). |
| `ADMIN_PHONE_NUMBER` | Your own WhatsApp number, **not** the number of the bot, with country code and without `+`: `15550001111`. It tells the bot who its owner is. |
| `TIMEZONE` | Your time zone, for example `Asia/Riyadh`. Countdowns and scheduled messages use it. |
| `WAHA_IMAGE` | Only for computers with an ARM processor, like a Raspberry Pi or an ARM cloud server: `devlikeapro/waha:arm`. Everybody else keeps `devlikeapro/waha:chrome`. |

The rest can stay as it is.

> **Never share `.env`.** It holds your passwords and keys.

### Make a good password

This prints a long random one. Copy it behind the `=`, without spaces.

On Windows:

```powershell
-join ((1..24) | ForEach-Object { '{0:x2}' -f (Get-Random -Maximum 256) })
```

On Linux or Mac:

```bash
openssl rand -hex 24
```

## 3. Start the bot

```bash
docker compose up -d --build
```

The first time takes several minutes: Docker downloads the programs and the model that cuts out backgrounds (179 MB). Later starts are much faster.

## 4. Open the dashboard

Open <http://localhost:8080>. On a server, write the server's address instead of `localhost`.

- **Username:** `admin`, or your `ADMIN_USERNAME` from `.env`.
- **Password:** your `ADMIN_PASSWORD` from `.env`.

The page opens in Arabic. The button **English** below the form changes the language, and the page remembers it.

If you left the password empty, look for the line `Generated dashboard password:` in the bot's log:

```bash
docker compose logs bot
```

The name, password and number in `.env` only count when the bot starts for the very first time. After that, change them on the page **Settings**.

## 5. Link the phone

{% include picture.html name="link-phone" size="1200x760" alt="The window of the dashboard with the QR code" %}

1. On **Overview**, click **Show QR code**. It can take a minute until the code appears.
2. Take the phone with the bot's number and open WhatsApp.
3. Open **Settings** (iPhone) or the menu with the three dots (Android), then **Linked devices** and **Link a device**.
4. Point the phone at the code. The code renews itself.

When the page says **Your phone is linked**, you are done.

## 6. Try it

Write to the bot from **another** WhatsApp account:

```text
ping
```

The bot answers that it is online. In a group, write `-ping`. The bot doesn't answer `ping` from its own number.

## 7. Recommended: save disk space

WAHA keeps a copy of every picture and video WhatsApp shows it. After some weeks that is several GB. This script deletes the copies every hour and keeps your login. It also lets the bot send stickers with sound, and videos on ARM computers.

```bash
python scripts/patch_waha_sound_stickers.py --container waha-bot-waha --restart
```

It needs Python on the computer where Docker runs. Run it again after every update.

Next: [the first settings](first-settings.md). If something didn't work, look at [Problems and answers](problems.md).
