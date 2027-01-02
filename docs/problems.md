---
title: Problems and answers
lead: What to do when something doesn't work. Start with the page Overview, it shows if WhatsApp is connected.
---
## The QR code doesn't appear

Wait a minute, it appears by itself. If it doesn't, click **Restart** on **Overview**. Then look if all parts are running:

```bash
docker compose ps
docker compose logs waha
```

When **Overview** says **Connected**, you don't need a code.

## The bot doesn't answer at all

1. **Overview** has to say **Connected**, and **The bot is on**.
2. If both are right, click **Reconnect**.
3. Is the number on the **Blacklist**?
4. Write from another account. The bot doesn't answer `ping` from its own number.
5. Look into the log: `docker compose logs bot`

## It answers in private chats but not in groups

- Built-in commands need the `-` in groups: `-help`, not `help`.
- For your own commands, switch on **My commands in groups** on **Overview**.
- For `-delete` and `-kick`, make the bot an admin of the group.
- `-all` is only for you and your right hands, until you switch on **Everybody may use it** under **Features**, then **Group tools**.

## YouTube downloads fail

YouTube often blocks servers. Open **Features**, then **Video downloads**. Click **Update the program**, then **Check now**. If it still fails, [log in with a spare account](downloads.md#youtube).

## Instagram asks for a login

The account and the post have to be public. Posts with pictures often need [a login with a spare account](downloads.md#instagram), and some servers are blocked.

## "The Gemini key is missing"

[Add a free key](first-settings.md#add-a-gemini-key), click **Save**, then **Test**.

## "The limit is reached"

Either your free Gemini key reached its limit, or you reached your own limit for summaries.

- Gemini has a limit for each minute and one for each day. Wait and try again.
- For your own limit, change **Summaries per person** under **Features**, then **Summaries**. `0` means no limit.

## The disk is getting full

Run [the script that deletes WhatsApp's copies](install.md#7-recommended-save-disk-space). You have to run it again after every update.

## I forgot the password of the dashboard

[Set a new one](backup.md#change-the-password).
