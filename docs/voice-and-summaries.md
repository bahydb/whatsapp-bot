---
title: Voice to text and summaries
menu: Voice and summaries
lead: Read a voice message instead of listening to it, or get a long message in one or two sentences.
---
Both use Google Gemini and need a free key. [How to add it](first-settings.md#add-a-gemini-key).

> **What leaves your server:** the voice message, text or picture you ask about is sent to Google. Nothing else is. More in [Privacy](privacy.md).

## Voice to text

Reply to a voice message or an audio file with the command.

<div class="chat"><div><b>Omar</b>Voice message, 0:14</div><div class="you"><b>You</b><q>Omar: Voice message</q>-transcribe</div><div><b>Bot</b>I am running late, start without me. The key is with the neighbour on the second floor.</div></div>

| English | Arabic |
|---|---|
| `-transcribe`, `-text` | `-اكتبها` |

- The text is in the language that was spoken.
- If something is hard to hear, you get the closest text and a note that the audio is unclear.
- The longest voice message is 10 minutes. You can choose 5 to 60 minutes.
- Under **Features**, then **Voice to text**, you can keep the command for yourself and your right hands.

{% include picture.html name="features-voice" size="1200x800" alt="The card Voice to text on the page Features" %}

## Summaries

Reply to a text, voice message, picture or video.

| Command | The answer is in |
|---|---|
| `-summarize` | English |
| `-لخصها` | Arabic |

You get one or two sentences. Long messages get a few points too. When somebody else's summary is still running, yours starts after it.

Under **Features**, then **Summaries**, you choose who may use them, how many each person may ask for (`0` means no limit), and the longest voice message or video.
