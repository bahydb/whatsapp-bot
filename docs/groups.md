---
title: Groups
lead: Mention everybody, keep lists of people, and keep the group tidy.
---
In groups, every built-in command needs the `-` at the start.

## Mention everybody

`-all`, `-everyone` or `-منشن الكل` mentions all members in one message. You can write a note after it.

<div class="chat"><div class="you"><b>You</b>-all Meeting at 8</div></div>

Only you and your right hands may use it. To allow everybody, switch on **Everybody may use it** under **Features**, then **Group tools**.

{% include picture.html name="features-groups" size="1200x700" alt="The card Group tools on the page Features" %}

## Mention lists

A list holds some members of a group, for example the football team. You and your right hands make the lists, and everybody in the group can use them.

| To do this | Write |
|---|---|
| Make a list, or add members | `-add @Sara @Omar team` |
| Mention the whole list | `-team` |
| Take a member out | `-remove @Omar team` |
| Delete the list | `-delete team` |

The name can be in any language. A list without members is deleted by itself. The words `-add`, `-remove` and `-delete` can't be changed.

## Keep it tidy

For these, **make the bot an admin of the group**.

| Command | What it does | Who may use it |
|---|---|---|
| `-delete`, `-del`, `-احذفها` | Deletes the message you reply to | Everybody for messages of the bot. Group admins and the owner for all others. |
| `-kick`, `-اطرد` | Removes the member you reply to or mention | Group admins, owner, right hands |

Nobody can remove the owner or the bot with it. If somebody tries to remove the owner, the bot refuses. You can choose a **protection sticker** on the page **Settings**, and the bot answers with it.

## Ignore somebody

Reply to a message of that person with `-ban` or `-حظر`. From then on the bot ignores the number everywhere. `-unban` or `-فك الحظر` takes it back. You find all of them on the page **Blacklist**.

## Helpers

In a group, `-add right hand @Sara` makes Sara your right hand, who may use almost every command you may use. `-remove right hand @Sara` takes it back. Only the owner can do this. The page **Settings** has the same list.

## When the bot is added to a group

The bot writes to you when somebody adds it to a new group, so you always know where it is.
