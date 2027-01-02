---
title: Update, backup and move
lead: Your data is in one folder, so keeping it safe is easy.
---
## Update

```bash
git pull
docker compose up -d --build
```

Your `.env` and your `data` folder are not touched. Afterwards run [the script for the disk space](install.md#7-recommended-save-disk-space) again, and look into `.env.example` for new settings.

## Backup

1. Stop the bot, so its files are closed: `docker compose stop`
2. Copy the folder `data` and the file `.env` to a safe place.
3. Start it again: `docker compose start`

To restore, stop the bot, put both back in the same place, and start it.

### Something was deleted by mistake

The bot copies its database once a day by itself and keeps the last seven copies in `data/bot/backups`. To go back to one of them:

1. Stop the bot: `docker compose stop bot`
2. In `data/bot`, delete `bot_database.db`, and also `bot_database.db-wal` and `bot_database.db-shm` if they are there.
3. Copy the file of the day you want from `backups` to `data/bot` and rename it to `bot_database.db`. On Linux you may need `sudo`.
4. Start the bot: `docker compose start bot`

These copies are on the same computer and don't contain your media files. They don't replace a real backup.

## Move to another computer

1. Copy the whole project folder, with `.env` and `data`.
2. Install Docker there and run `docker compose up -d --build`.
3. If **Overview** doesn't say **Connected**, scan the QR code again.

## Change the password

If you can log in, open **Settings**, then **Login of this page**. You need the old password too.

If you forgot it, run this while the bot is running:

```bash
docker compose exec bot python scripts/reset_password.py
```

Type a new password, or press Enter for a random one. Changing `ADMIN_PASSWORD` in `.env` doesn't help, because it only counts at the very first start.

## Where everything is

| Folder | What is in it | Setting in `.env` |
|---|---|---|
| `data/bot` | Database, media files, logins for downloads | `BOT_DATA_DIR` |
| `data/waha_sessions` | The WhatsApp login | `WAHA_SESSIONS_DIR` |
| `data/yt_profile` | The browser for the YouTube login | `YT_PROFILE_DIR` |
