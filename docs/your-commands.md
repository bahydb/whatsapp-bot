---
title: Your own commands
lead: When somebody writes this, answer that. A new bot has no commands of its own, so the page is empty at the start.
---
Open **My commands** and click **New command**. At the side, on a phone at the bottom, you see how the answer will look in WhatsApp.

{% include picture.html name="new-command" size="1200x860" alt="The window for a new command, with a preview of the answer" %}

## 1. When somebody writes

Enter one or more words with commas between them, and choose when the bot answers.

| Choice | The bot answers when the message | Example for the word `price` |
|---|---|---|
| **is exactly this** | is only this word | `price` |
| **contains it** | has the word anywhere | `what is the price?` |
| **starts with it** | begins with the word | `price of the blue one` |
| **mentions the bot (@bot)** | mentions the bot and has the word | `@bot price` |
| **Every message** | comes from one of the numbers you enter | anything |

Arabic letters that people write in two ways count as the same: `أ إ آ ا`, and `ه ة`.

## 2. The bot answers with

- **Text.** For several answers, put `---` on a line of its own between them. The bot picks one by chance.
- **Sticker**, **picture or video**, or **file** from the media library. Pictures, videos and files can have a text below them.
- **[Countdown](countdowns.md)**: how long until something.
- **Repeat:** the bot repeats what was written and adds your text to it.

## 3. Options

- Quote the message, or answer the message that was replied to.
- Only when the bot is mentioned.
- Only for you and your right hands, or only for some numbers.

## In groups

Your commands answer everybody when **My commands in groups** is on (page **Overview**). Otherwise they answer only you, your right hands, and messages that mention the bot.

The built-in commands come first, so a command of yours can't replace one of them. Only `ping` is an exception.

{% include picture.html name="my-commands" size="1200x760" alt="The page My commands with five examples" %}
