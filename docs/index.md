---
title: Your own WhatsApp bot
menu: Overview
lead: It makes stickers, downloads videos, turns voice messages into text and answers with your own commands. It runs on your computer or server, and you control it from a web page.
---
<p class="start"><a href="install.html">Install the bot</a><a href="commands.html">See all commands</a></p>

<div class="chat"><div><b>Sara</b>Dinner is on Friday at 8 instead of 7, because Omar works late. Same place as last time. Please bring the big table, and tell Lina too, she is not in this group.</div><div class="you"><b>You</b><q>Sara: Dinner is on Friday at 8 instead of 7 …</q>-summarize</div><div><b>Bot</b>Dinner on Friday moves to 8, same place. Bring the big table and tell Lina.</div></div>

{% include picture.html name="overview" size="1200x815" alt="The first page of the dashboard: WhatsApp is connected, and a list shows the first steps" %}

## What it can do

<ul class="features">
<li><a href="stickers.html"><strong>Stickers</strong><span>From photos, GIFs and videos, with sound or without the background</span>{% include icon.html name="on" %}</a></li>
<li><a href="downloads.html"><strong>Downloads</strong><span>YouTube Shorts, Instagram, X and TikTok</span>{% include icon.html name="on" %}</a></li>
<li><a href="voice-and-summaries.html"><strong>Voice to text, summaries</strong><span>Reads long voice messages and texts for you, with Google Gemini</span>{% include icon.html name="on" %}</a></li>
<li><a href="your-commands.html"><strong>Your own commands</strong><span>When somebody writes this, answer that</span>{% include icon.html name="on" %}</a></li>
<li><a href="countdowns.html"><strong>Countdowns</strong><span>To a game release, payday or the next holidays</span>{% include icon.html name="on" %}</a></li>
<li><a href="scheduled-messages.html"><strong>Scheduled messages</strong><span>Once, or every day, week, month or year</span>{% include icon.html name="on" %}</a></li>
<li><a href="groups.html"><strong>Groups</strong><span>Mention everybody, make mention lists, delete messages, remove members</span>{% include icon.html name="on" %}</a></li>
</ul>

## What you need

- A computer or Linux server that stays on, with about **2 to 4 GB of free memory**.
- **Docker**, a free program that runs the bot and its helpers in separate boxes. You don't have to install Python.
- A phone with **WhatsApp** and a number for the bot.
- A **free Gemini key** from Google, only if you want voice to text and summaries.

> **Use a spare phone number.** The bot talks to WhatsApp through WAHA, which is not an official WhatsApp program. WhatsApp may block a number that is used by a bot.

Ready? [Install the bot](install.md). Most of the time goes into waiting for the first start.
