---
title: Countdowns
lead: Somebody asks how long until the holidays, and the bot knows. A countdown is one of the answers for your own commands.
---
Open **My commands**, click **New command** and choose **Countdown** as the answer.

{% include picture.html name="countdown" size="1200x860" alt="The window for a countdown to two holidays" %}

## Five kinds

| Kind | Good for |
|---|---|
| **One time** | A game release, an exam, a wedding. It can repeat every year, like a birthday. |
| **Daily** | The same time every day |
| **Weekly** | The weekend |
| **Monthly** | Payday. Day 31 means the last day in a shorter month. |
| **Day zones** | Holidays: things with a first and a last day. One command can hold many of them. |

## Day zones

The answer changes by itself:

- **Before:** how much time is left, and how many days it lasts.
- **During:** which day it is today, and how much is left.
- **After:** the countdown to the next one. Zones can repeat every year.

## Write it in your language

The ready-made answer is in Arabic, with the right word for each number (`5 أيام`, `13 يوم`). For **one time** and **day zones** you can write your own text, for example:

```text
{title}: {days} days and {hours} hours to go
```

| Word | What the bot puts there |
|---|---|
| `{title}` | The name you gave it |
| `{days}`, `{hours}`, `{minutes}`, `{seconds}` | The time that is left |
| `{start}`, `{end}` | First and last day (day zones) |
| `{total}` | How many days it lasts (day zones) |
| `{day}` | Which day it is now (day zones) |

Countdowns use the `TIMEZONE` from your `.env` file.
