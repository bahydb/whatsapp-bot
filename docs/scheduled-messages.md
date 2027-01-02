---
title: Scheduled messages
lead: Messages the bot sends by itself, for example every Friday at 12:00.
---
{% include picture.html name="scheduled-messages" size="1200x720" alt="The page Scheduled messages with three examples" %}

## Make one

1. Open **Scheduled messages** and click **New message**.
2. Write the text. You can add a file from the media library.
3. Choose when: once, or every day, week, month or year.
4. Choose the groups and phone numbers, at most 50.
5. Click **Save**.

To see it in WhatsApp first, click the pencil on its card and then **Send me a test**. Only you get the test.

{% include picture.html name="new-scheduled-message" size="1200x840" alt="The window for a new scheduled message" %}

## Good to know

- The times are in your time zone, `TIMEZONE` in `.env`.
- Day 31 means the last day in a shorter month.
- Each card shows when the message goes out next, and how it went the last time.
- If the bot is off or WhatsApp is not connected at that time, the message waits up to an hour. After that it is skipped, and the card says **Missed**.

> **Write only to people who want it.** WhatsApp can block numbers that write to many strangers.
