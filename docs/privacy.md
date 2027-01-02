---
title: Privacy
lead: The bot runs on your own computer or server. This page says what stays there and what leaves it.
---
## What stays with you

- The database with your settings, commands, scheduled messages, blacklist and mention lists
- Your media files
- The logins of WhatsApp, YouTube and Instagram, and the `.env` file

Messages still go through WhatsApp's servers, the same way as with WhatsApp Web.

## What goes to Google Gemini

Only when somebody uses one of these features, and only with your own key:

| Feature | What is sent |
|---|---|
| **Voice to text** | The voice message or audio file you ask about |
| **Summaries** | The message you ask about: its text, its picture, what is said in it, or still pictures of the video |
| **Downloads from X** | The text of the post, to translate it. Texts that are only Arabic are not sent. |

Without a Gemini key, nothing is sent.

## What goes to download sites

For a download, your server opens the link at YouTube, Instagram, X or TikTok. For TikTok it may also ask the public service `tikwm.com`. These sites see the network address of your server, like with every visit to a website.
