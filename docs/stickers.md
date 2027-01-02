---
title: Stickers
lead: Turn a photo, GIF, video or another sticker into a WhatsApp sticker.
---
Send the picture with the command below it, or reply to a picture with the command.

<div class="chat"><div><b>Omar</b>Photo of his cat</div><div class="you"><b>You</b><q>Omar: Photo</q>-sticker p</div><div><b>Bot</b>Sticker of the cat, without the background</div></div>

| English | Arabic |
|---|---|
| `-sticker`, `-s` | `-ستكرها`, `-لصقها` |

## Extra letters

Write them after the command, in any order.

| Letter | Arabic | What it does |
|---|---|---|
| `p` or `png` | `ش` | Removes the background. For photos and stickers that don't move. |
| `s` or `sound` | `ص` | Keeps the sound of a video in the sticker. |
| `r` or `rights` | `ح` | Puts your WhatsApp name on the sticker. |
| `r "text"` | `ح "text"` | Puts your own text on the sticker. |

For example `-sticker s r "hello"` makes a sticker with sound and the name "hello".

## Good to know

- **Long videos:** WhatsApp limits how big a moving sticker may be. The bot uses as much from the start of the video as fits, and tells you how much it left out.
- **No sound in the video:** you get a normal sticker and a short note.
- **Removing the background** happens on your own server. No picture is sent anywhere. It works best with a clear person or object.
- **Stickers with sound** need [step 7 of the installation](install.md#7-recommended-save-disk-space).

## Settings

On **Features**, the card **Stickers** has the name that stands on every sticker, the extra letters, and the limits for moving stickers. You can leave all of it as it is.

{% include picture.html name="features-stickers" size="1200x830" alt="The card Stickers on the page Features" %}
