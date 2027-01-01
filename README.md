# WhatsApp Bot with an Admin Dashboard

This project runs a WhatsApp bot on your own computer or server. People talk to the bot on WhatsApp, and you control it from a web page (the dashboard). The bot talks to WhatsApp through a helper program called WAHA (WhatsApp HTTP API).

The dashboard works in Arabic and English, on a computer and on a phone, with light or dark colours.

![The first page of the dashboard on a computer. The number is made up.](docs/overview.png)

---

## 1. What the bot can do

- **Custom commands**: you make your own rules in the dashboard ("when someone writes X, answer Y").
- **Scheduled messages**: the bot sends a message by itself to the groups and numbers you choose: once, or every day, week, month or year. For example every Friday at 12:00.
- **Sticker maker**: turns photos, GIFs, videos and stickers into WhatsApp stickers. It can keep the sound, add your name or custom text, and remove the background of photos and still stickers.
- **Video downloads**: downloads videos from YouTube Shorts, Instagram Reels, posts and stories, X (Twitter) and TikTok (without the watermark). Posts with pictures work too.
- **Voice transcription**: turns voice notes and audio files into written text using Google Gemini.
- **Smart summaries**: makes a short summary of a text message, voice note, image or video, in Arabic or English, using Google Gemini.
- **Mention everyone and named mention lists**: mentions all members of a group, or only the members of a list you make for that group.
- **Moderation**: deletes messages and removes members from a group. The owner can also block (ban) a number so the bot ignores it.
- **Group alerts**: sends the owner a private WhatsApp message when the bot is added to a new group.
- **Owner protection sticker**: sends a sticker you choose if someone tries to remove the bot owner from a group.
- **Silence switches**: mutes error replies or system replies, one by one or all at once, without turning features off.
- **Dashboard in two languages**: every command, text, limit and switch of the bot can be changed on a web page, in Arabic or English.

---

## 2. What you need

- A computer or Linux server with **Docker Desktop** (Windows or Mac) or **Docker** with the Compose plugin (Linux), and about **2 to 4 GB of free memory**. Docker is a program that runs the bot and its helpers in separate boxes called containers, so you do not have to install Python yourself.
- A phone with **WhatsApp** and a phone number for the bot.
- A **free Google Gemini API key** only if you want voice transcription and smart summaries. You can get one at <https://aistudio.google.com/apikey>. The key is a secret password for Google's AI service. Summaries also work with this same key.
- Some free disk space for the Docker images, the picture model, uploaded files and downloaded videos.

> **Warning:** WAHA is an unofficial WhatsApp client. WhatsApp may block a phone number that is used by a bot. It is safer to use a spare phone number for the bot, not your main number.

---

## 3. Install with Docker, step by step

### Step 1: Install Docker and get the files

1. Install Docker Desktop on Windows or Mac, or Docker with Compose on Linux, and start it. Make sure it is running before the next steps.
2. Open a terminal (the text window where you type commands; on Windows use PowerShell).
3. Download the project in one of these ways:
   - With git: `git clone <address of this repository>`
   - Or download the ZIP file from the repository page and unpack it.
4. Go into the project folder:
   ```powershell
   cd <project folder>
   ```

### Step 2: Make your settings file (`.env`)

The file `.env` holds your private settings. Copy the example file to make it.

On Windows PowerShell:
```powershell
Copy-Item .env.example .env
```

On Linux or Mac:
```bash
cp .env.example .env
```

Open `.env` in a simple text editor (for example Notepad on Windows). Fill in these values:

- `ADMIN_USERNAME`: the name you use to log in. The default is `admin`; you can keep it or change it.
- `ADMIN_PASSWORD`: your dashboard password. Choose a long one; the next box shows how to make a random one. If you leave it empty, the bot makes a password by itself and shows it once in its log (step 4).
- `ADMIN_PHONE_NUMBER`: your own WhatsApp number (not the bot's number), with country code and without `+`. Example: `15550001111`. This is the owner's number. You can also set it later on the Settings page.
- `GEMINI_API_KEY` (optional): paste your free Gemini key here, or leave it empty and add the key later on the dashboard.
- `TIMEZONE`: your time zone, for example `Asia/Riyadh`. It is used for countdowns and times in messages.
- `WEB_WORKERS`: how many copies of the bot run at the same time. The example sets `2`. Two is enough for most people. Fewer workers need less memory.

- `WAHA_IMAGE`: only for ARM computers such as a Raspberry Pi or an ARM cloud server: change it to `devlikeapro/waha:arm`. Normal PCs and servers keep `devlikeapro/waha:chrome`.

Leave the other values as they are unless you have a reason to change them.

**How to make a long random value** (for `ADMIN_PASSWORD`, and for `TICKET_NOTIFY_SECRET` or `WAHA_API_KEY` if you use them):

On Windows PowerShell:
```powershell
-join ((1..24) | ForEach-Object { '{0:x2}' -f (Get-Random -Maximum 256) })
```

On Linux or Mac:
```bash
openssl rand -hex 24
```

Or with Python, on any system:
```bash
python -c "import secrets; print(secrets.token_urlsafe(24))"
```

Copy the printed text after the `=` sign in `.env`, with no spaces around it. Do not share `.env` with anyone; it contains your secrets.

### Step 3: Start the bot

In the project folder, run:
```bash
docker compose up -d --build
```

The first time takes several minutes. Docker downloads the programs and Python packages and also downloads the picture model (about 179 MB) used for sticker background removal. Later starts are much faster.

### Step 4: Open the dashboard and log in

Open <http://localhost:8080> in your browser. On a server, use the server's address instead of `localhost`. The port is set by `BOT_PORT` in `.env` (default `8080`).

- Username: the `ADMIN_USERNAME` from `.env` (default `admin`).
- Password: the `ADMIN_PASSWORD` from `.env`.
- If `ADMIN_PASSWORD` is empty, the bot makes a random password and prints it **once** in the log when it creates its database. Show the log and look for the line `Generated dashboard password:`:
  ```bash
  docker compose logs bot
  ```

Click **Log in**. The page opens in Arabic; the button **English** below the form changes the language, and the page remembers it.

The `ADMIN_USERNAME` and `ADMIN_PASSWORD` from `.env` are only used when the database is created for the first time. After that, change them on the **Settings** page under **Login of this page**. It is the same with `ADMIN_PHONE_NUMBER` (now on the **Settings** page) and `STICKER_PACK_AUTHOR` (now under **Features** > **Stickers**).

### Step 5: Link your WhatsApp number (QR code)

The **Overview** page shows a card called **First steps**. It leads you through the most important things, one after the other.

1. Next to **Link your phone**, click **Open** (or click **Show QR code** at the top of the page).
2. Take the phone that will be the bot and open WhatsApp.
3. Open **Settings** (iPhone) or the menu with the three dots (Android), then **Linked devices** > **Link a device**.
4. Point the phone at the code on the screen. The code is renewed by itself.
5. When the page says **Your phone is linked**, you are done. **Overview** now shows **Connected**.

It can take a minute until WhatsApp has started and the code appears.

### Step 6: Test it

From another WhatsApp account (not the number linked to the bot), send this to the bot's number:

```
ping
```

If the bot replies, it is working. In a group, write `-ping`. The bot does not answer `ping` from its own account.

### Step 7 (recommended): less disk space, stickers with sound, and videos on ARM computers

WAHA keeps a copy of every picture and video that WhatsApp shows it, several GB after some weeks. It also cannot send stickers with sound, and its ARM version cannot send videos. A small script changes that: the copies are deleted every hour, your login stays. It needs Python on the computer where Docker runs:

```bash
python scripts/patch_waha_sound_stickers.py --container waha-bot-waha --restart
```

Run it again whenever Docker has made a new WAHA container, for example after an update. Without this step the disk fills up slowly, and the bot sends these stickers without sound.

---

## 4. First settings

![Three pages of the dashboard on a phone, in English and Arabic, light and dark](docs/phone.png)

The menu is on the side of the page; on a phone it is at the bottom, and **More** shows the rest of it. The bot, your commands and the built-in commands are switched on and off at once. On the pages **Features** and **Settings**, a bar with **Save** and **Undo** appears as soon as you change something.

### Settings

- **Your WhatsApp number**: your own number with country code and without `+`, for example `15550001111`. It tells the bot who its owner is: you may use every command, and the bot sends its alerts to you.
- **Right hands** (optional): the numbers of people who help you. They may use the commands for admins.
- **Protection sticker** (optional): when somebody tries to remove you from a group with `-kick`, the bot refuses and answers with this sticker. Upload a picture or choose one from the media library.
- **Ticket alerts** (optional): another program can report a new support ticket with `POST /api/notify/new-ticket`, and the bot writes to the numbers you enter here. This needs `TICKET_NOTIFY_SECRET` in `.env`; the other program sends that secret in the header `X-Notify-Secret`. **Send a test** tries it.
- **Login of this page**: a new username or a new password. Your password of today is needed for both.
- **Addresses**: where the parts of the bot are reached.

### Overview

- **The bot is on**: the main switch. It is also in the menu. When it is off, the bot answers nobody.
- **My commands in groups**: switch this on if your own commands (section 6) should answer everybody in groups. The built-in commands with `-` always work in groups.
- **Start**, **Stop** and **Restart** are for the connection to WhatsApp. **Reconnect** helps when WhatsApp is connected but no messages arrive.

### Features

- **Stickers**: the name on the sticker, the extra letters (section 5) and the limits of moving stickers. You can leave all of it as it is.
- **Video downloads**: the text below a downloaded video, and the logins to YouTube and Instagram (see section 10 if a download does not work).
- **Voice to text**: paste your free **Gemini key** here and click **Save**, then **Test**. The same key is used for summaries. Everything under **Rarely needed** can stay as it is.
- **Summaries**: who may use them, how many each person may ask for, and the longest voice message or video.
- **Group tools**: who may call the whole group with `-all` and an overview of the commands for admins.

### Built-in commands

- **Commands**: switch every built-in command on or off and change its words. A few words cannot be changed.
- **Error texts** and **Other texts**: change what the bot writes, or mute it: one text with its own switch, or all of them at once. The commands keep working when their texts are muted.

### Scheduled messages

Messages the bot sends by itself. Click **New message**, write the text (a file from the media library is possible too), choose when, and choose the groups and phone numbers (at most 50).

- The times are in the time zone of the bot (`TIMEZONE` in `.env`). Day 31 means the last day in a shorter month.
- Each card shows when the message goes out next, and how it went the last time. **Send me a test** sends a saved message only to you.
- When the bot is switched off or WhatsApp is not connected at that time, the message waits for up to an hour. After that it is skipped, and the card says **Missed**.
- Send only to people who want it: WhatsApp can block numbers that write to many strangers.

### Media library and blacklist

- **Media library**: pictures, stickers, PDF files and mp4 videos (`.webp`, `.jpg`, `.jpeg`, `.png`, `.gif`, `.pdf`, `.mp4`) that your own commands and scheduled messages can send.
- **Blacklist**: numbers the bot never answers. **Block** adds one, **Unblock** removes it.

---

## 5. Every built-in command

- In **groups**, built-in commands need the leading `-` (for example `-help`).
- In **private chats**, the `-` is optional (both `help` and `-help` work).
- The bot answers in the same language as the command.
- The words below are the default words. You can switch them off and change most of their words on the page **Built-in commands**.

### Stickers

| English word | Arabic word | What it does | Who may use it | Example |
|---|---|---|---|---|
| `-sticker`, `-s` | `-ستكرها`, `-لصقها` | Makes a WhatsApp sticker from a photo, GIF, video or existing sticker. Send it with the media, or reply to the media with the command. | Everyone | Reply to a photo with `-ستكرها ش` |

Extra letters you can add after the sticker command, in any order:

- `s` or `sound` (Arabic `ص`): keep the sound of a video inside the sticker. If the video is silent, the bot sends a normal sticker with a note.
- `r` or `rights` (Arabic `ح`): put your WhatsApp name as the sticker credit.
- `r "text"` or `ح "text"`: put your own text as the credit, for example `-sticker r "hello"`.
- `p` or `png` (Arabic `ش`): remove the background of a photo or still sticker, so it becomes transparent. This uses the picture model on your server.

Examples: `-sticker s r "hello"`, `-ستكرها ش`.

### Downloading videos

| English word | Arabic word | What it does | Who may use it | Example |
|---|---|---|---|---|
| `-download <link>`, `-dl <link>` | `-حملها <link>` | Downloads a video and sends it: YouTube Shorts, Instagram Reels, posts and stories, X (Twitter), and TikTok (without a watermark). It also sends the pictures of Instagram, X and TikTok posts, at most 20 files. An Instagram video longer than 3 minutes is not downloaded, and the bot says so. Stories need the Instagram login. Put the link in the same message (before or after the command), or reply to a message that has a link. For X posts, the text of the post is sent with the video (Arabic and English stay as they are; other languages are translated to English when a Gemini key is set). | Everyone | `-حملها <link>` or reply to a message with `-download` |

If a download fails, only admins get an error message.

### Voice transcription

| English word | Arabic word | What it does | Who may use it | Example |
|---|---|---|---|---|
| `-transcribe`, `-text` | `-اكتبها` | Turns a voice note or audio file into text using Google Gemini. Reply to the audio message with the command. Needs a Gemini key. If the speech is unclear, the bot sends the closest text it has with a note that the audio is unclear. The longest voice message is 10 minutes; you can choose 5 to 60 minutes on the Features page. | Everyone, or only admins (**Only for admins** under **Features** > **Voice to text**) | Reply to a voice note with `-اكتبها` |

### Smart summaries

| English word | Arabic word | What it does | Who may use it | Example |
|---|---|---|---|---|
| `-summarize` | `-لخصها` | Tells you in one or two sentences what the message you replied to says. Long messages get a few points too. Works with text messages, voice notes, images and videos. `-لخصها` answers in Arabic; `-summarize` answers in English. Needs a Gemini key. | Everyone, or only admins. Each person can ask a limited number of times | Reply to a long message or voice note with `-لخصها` |

### Mention everyone and mention lists (groups only)

| English word | Arabic word | What it does | Who may use it | Example |
|---|---|---|---|---|
| `-all`, `-everyone` | `-منشن الكل` | Mentions every member of the group in one message. You can write a note after the command. | Bot owner, right-hand numbers and numbers in `MENTION_ALL_WHITELIST`; or every member when **Everybody may use it** is switched on under **Group tools** | `-all Meeting at 8` |
| `-add @member1 @member2 <list name>` | — (English words only) | Makes a new mention list for this group, or adds members to an existing list. | Bot owner and right-hand numbers | `-add @member1 @member2 family` |
| `-remove @member <list name>` | — (English words only) | Takes members out of a mention list. If the last member is removed, the list is deleted. | Bot owner and right-hand numbers | `-remove @member1 family` |
| `-delete <list name>` | — (English words only) | Deletes a mention list. (Without a list name, `-delete` deletes a message; see below.) | Bot owner and right-hand numbers | `-delete family` |
| `-<list name>` | `-<list name>` | Mentions everyone in that saved list. | Anyone in the group | `-family`, `-العائلة` |

The words `-add`, `-remove` and `-delete` cannot be changed, but the name of a list can be in any language.

### Moderation (mostly groups)

| English word | Arabic word | What it does | Who may use it | Example |
|---|---|---|---|---|
| `-delete`, `-del` | `-احذفها` | Deletes the message you replied to. Everyone can delete messages sent by the bot. For other messages in a group, only group admins and the bot owner can delete them, and the bot must be an admin in the group. | Everyone (for bot messages); group admins and bot owner (for other messages) | Reply to a message with `-delete` |
| `-kick` | `-اطرد` | Removes a member from the group. Reply to the member's message or mention them. The bot must be an admin in the group. Nobody can kick the bot owner or the bot itself; if someone tries to kick the owner, the bot sends the owner protection sticker. | Group admins, bot owner and right-hand numbers | `-kick @15550001111` |
| `-ban`, `-unban` | `-حظر`, `-فك الحظر` | Makes the bot ignore a number from now on (ban), or lets it answer again (unban). Reply to that person's message. | Bot owner and right-hand numbers | Reply to a message with `-حظر` |
| `-add right hand`, `-remove right hand` | — (English words only) | Gives or removes assistant admin rights for the person you reply to or mention. You can also set these numbers on the Settings page. | Bot owner only (in groups) | `-add right hand @member1` |

### Media library and general commands

| English word | Arabic word | What it does | Who may use it | Example |
|---|---|---|---|---|
| `-saveit`, `-save` | `-حفظ` | Saves the photo, video, sticker or file from the message (or the replied message) into the **Media library** of the dashboard. | Bot owner and right-hand numbers | Reply to a photo with `-saveit` |
| `-help`, `-commands` | `-المساعدة`, `-مساعدة`, `-اوامر`, `-الاوامر` | Shows the help menu. English words answer in English; Arabic words answer in Arabic. | Everyone | `-help` |
| `-ping` | `-ping` | Checks that the bot is connected and answers. | Everyone | `-ping` |

---

## 6. Your own commands

A new bot has no commands of its own. To make one, open **My commands** and click **New command**. On the right side (on a phone: at the bottom) you see how the answer will look in WhatsApp.

![The page "My commands" with five examples, in dark colours](docs/commands.png)

**1. When somebody writes**: enter one or more words, with commas between them, and choose when the bot answers:

| Choice | The bot answers when the message | Example with the word `price` |
|---|---|---|
| **is exactly this** | is only this word | `price` |
| **contains it** | has the word anywhere | `what is the price?` |
| **starts with it** | begins with the word | `price of the blue one` |
| **mentions the bot (@bot)** | mentions the bot and has the word | `@bot price` |
| **Every message** | comes from one of the numbers you enter | anything |

**2. The bot answers with**:

- **Text**. For several answers, put `---` on its own line between them; the bot picks one by chance.
- **Sticker**, **Picture or video**, **File**: choose a file from the media library or upload one, with a text below it if you like.
- **Countdown**: how long until something. It has five kinds: one time (like a game release, and it can repeat every year), daily, weekly, monthly, and day zones (like holidays). With day zones, one command can hold many of them, each with a first and a last day, and they can repeat every year: before them the bot says how much time is left and how long they last, during them which day it is and how much is left of them, and afterwards it counts down to the next ones. For one time and for day zones you can change what the bot says. The Arabic words follow the number (5 أيام, 13 يوم). It uses `TIMEZONE` from `.env`.
- **Repeat**: the bot repeats what was written and adds your text to it.

**3. Options**: quote the message; answer the message that was replied to; only when the bot is mentioned; only for admins; only for some numbers.

Every command has a switch, and buttons to edit, copy and delete it. The search finds commands by their words and answers.

The built-in commands come first, so your own command cannot replace one of them (`ping` is the only exception). In groups your commands answer everybody when **My commands in groups** is on (page **Overview**). Otherwise they answer only you, your right hands, and messages that mention the bot.

---

## 7. Install without Docker (for people who want to change the code)

You need Python 3.12 or newer, `ffmpeg` and `ffprobe` on your PATH (used for audio, video and stickers), and WAHA running in Docker.

1. In the project folder, install the Python packages:
   ```bash
   pip install -r requirements.txt
   ```
2. Make `.env` from `.env.example` as in section 3. For this setup add or set:
   - `WAHA_URL=http://127.0.0.1:3000` (where the bot finds WAHA)
   - `WAHA_WEBHOOK_URL=http://host.docker.internal:8080/webhook` (where WAHA in Docker sends new messages to the bot). If you changed `BOT_PORT`, use that port instead of `8080`.
   - Keep `BOT_BIND_IP` as in `.env.example` so the WAHA container can reach the bot, and `BOT_PORT=8080`.
3. Start only WAHA with Docker: `docker compose up -d waha`. The bot tells WAHA by itself where to send new messages. Docker Desktop on Windows and Mac knows the name `host.docker.internal`; on Linux, use the address of your computer in the Docker network instead (usually `172.17.0.1`).
4. Start the bot:
   ```bash
   python run_server.py
   ```
   Open <http://localhost:8080>.
5. Optional picture model for background removal (`-ستكرها ش`): download [isnet-general-use.onnx](https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx) (179 MB) into a folder named `models` next to `run_server.py`. The Docker image already includes it.
6. For YouTube downloads, yt-dlp needs a JavaScript runtime such as Deno. The Docker image includes Deno; without Docker, install Deno if YouTube downloads fail.

---

## 8. Put it on a server safely

If other people can reach your server, protect the bot:

- **Use HTTPS in front of the dashboard.** Put a reverse proxy in front of the dashboard (a small web server such as Nginx, Caddy or Apache that adds HTTPS and forwards requests to the bot). Set `BOT_BIND_IP=127.0.0.1` in `.env` so only the proxy on the same machine can reach port `8080`.
- **Do not open the WAHA port to the internet.** Keep `WAHA_BIND_IP=127.0.0.1` and `WAHA_PORT=3000` as they are, so WAHA is reachable only from the server itself.
- **Use a long password and API key.** Replace `ADMIN_PASSWORD` with a long random value (section 3). To protect WAHA itself, write a long random value into `WAHA_API_KEY` and set `WAHA_NO_API_KEY=False`, `WAHA_DASHBOARD_NO_PASSWORD=False` and `WHATSAPP_SWAGGER_NO_PASSWORD=False` in `.env`. The bot and WAHA both use `WAHA_API_KEY`.
- **Protect the ticket webhook** if you use it: set a long random `TICKET_NOTIFY_SECRET` in `.env`. Without it, `/api/notify/new-ticket` is switched off.
- **`WEB_WORKERS`**: how many worker processes (copies of the bot) run at the same time. More workers can handle more requests at once but need more memory. Fewer workers need less memory. The example value is `2`, which is enough for most people.
- **`TIMEZONE`**: your time zone name, for example `Asia/Riyadh`. It is used for countdowns and times in messages.
- Keep `.env` and the `data` folder private. They contain your passwords, keys and WhatsApp login.

---

## 9. Update, backup and move

### Where your data lives

With Docker, the data is stored in folders on your computer, set in `.env`:

- `BOT_DATA_DIR` (default `./data/bot`): the SQLite database `bot_database.db` (settings, commands, scheduled messages, blacklist, mention lists), the `assets` folder (uploaded and saved media), and login cookie files `cookies.txt` and `instagram_cookies.txt`. Inside the container it is `/data`.
- `WAHA_SESSIONS_DIR` (default `./data/waha_sessions`): the WhatsApp login session. Inside the WAHA container it is `/app/.sessions`.
- `YT_PROFILE_DIR` (default `./data/yt_profile`): the YouTube login browser profile. Inside the container it is `/data/yt_profile`.

### Update

In the project folder:
```bash
git pull
docker compose up -d --build
```
Your `.env` and your `data` folder are not touched. On start, the bot adds any new database tables or columns and new settings it needs. Check `.env.example` for new optional values after an update.

### Backup

1. Stop the bot so the database files are closed:
   ```bash
   docker compose stop
   ```
2. Copy your `data` folder (or the folders you set in `BOT_DATA_DIR`, `WAHA_SESSIONS_DIR` and `YT_PROFILE_DIR`) to a safe place.
3. Keep a copy of `.env` separately, because it holds your secrets.
4. Start again with `docker compose start`.

To restore, stop the bot (`docker compose stop`), put the folders back in the same places, and run `docker compose start`.

The bot also makes a copy of its database every day by itself. The last seven copies are in the folder `backups` next to the database (`data/bot/backups`). They help when something was deleted by mistake. To go back to one of them:

1. Stop the bot: `docker compose stop bot`
2. In `data/bot`, delete `bot_database.db`, `bot_database.db-wal` and `bot_database.db-shm` (the last two are not always there).
3. Copy the file of the day you want from `backups` to `data/bot`, and rename it to `bot_database.db` (on Linux you may need `sudo`).
4. Start the bot: `docker compose start bot`

These copies are on the same computer and do not contain your pictures and other media files, so still save the whole `data` folder somewhere else from time to time.

### Move to another computer

Copy the whole project folder, including `.env` and `data`, to the new computer. Install Docker there and run `docker compose up -d --build`. If **Overview** does not say **Connected**, scan the QR code again.

### Set a new dashboard password

- If you can log in: open **Settings** > **Login of this page**, type a new password and the one you use now, and click **Change**.
- If you forgot the password: run this in the project folder while the bot is running:
  ```bash
  docker compose exec bot python scripts/reset_password.py
  ```
  Type a new password, or press Enter to get a random one. The script prints the username and the new password. Without Docker, run `python scripts/reset_password.py`.

Changing `ADMIN_PASSWORD` in `.env` later does not change the password of an existing database; use the dashboard or the script above.

---

## 10. If something does not work

| What you see | Why | What to do |
|---|---|---|
| The QR code does not appear | WhatsApp is stopped or still starting, or WAHA cannot be reached | Wait a minute: the code appears by itself. If it does not, click **Restart** on **Overview**. Look at `docker compose ps` and `docker compose logs waha`. When **Overview** says **Connected**, no code is needed. |
| The bot does not answer private messages | The bot is switched off, WhatsApp is not connected, the sender is on the blacklist, or you write from the bot's own number (`ping` and `help` do not answer it) | Look at **Overview**: it has to say **Connected**, and **The bot is on**. If both are right, click **Reconnect**. Check the **Blacklist**. Send `-ping` from a different WhatsApp account. Look at the log: `docker compose logs bot`. |
| The bot answers in private chats but not in groups | The `-` is missing, or your own commands are switched off in groups, or the bot is not an admin of the group | Write built-in commands with `-` in groups, for example `-help`. For your own commands, switch on **My commands in groups** on **Overview**. For `-delete` and `-kick`, make the bot an admin of the group. `-all` is only for you and your right hands, unless **Everybody may use it** is on under **Features** > **Group tools**. |
| YouTube downloads fail | YouTube often blocks servers and changes how videos are served | Only admins get the error message. Open **Features** > **Video downloads**: click **Update the program** and then **Check now**. If it still fails, click **Log in to YouTube**, log in with a spare Google account inside the window, and click **I am logged in, save it**. |
| Instagram asks for a login, or a Reel or post is not downloaded | Most public Reels work without an account, but posts with pictures often need a login, and Instagram blocks some servers or private posts | Make sure the account and post are public. Open **Features** > **Video downloads** > **Instagram login** and log in with a spare Instagram account (not your own). Only admins get the error message. |
| Transcription or summaries say the Gemini key is missing | No Gemini API key is saved | Open **Features** > **Voice to text**, paste your key, click **Save** and then **Test**. You can also put `GEMINI_API_KEY` in `.env` and restart. |
| Transcription fails with a quota or limit message, or a summary says the limit is reached | The free Gemini key reached its daily limit or its requests-per-minute limit, or you reached your personal summary limit | Wait for the limit to reset (daily quota resets later; per-minute limit resets each minute). For summaries, change **Summaries per person** under **Features** > **Summaries**; `0` means no limit. |
| You forgot the dashboard password | The password is stored as a fingerprint in the database | Run `docker compose exec bot python scripts/reset_password.py` in the project folder and follow the prompt. If you never set `ADMIN_PASSWORD` and this is the first database, look for the line `Generated dashboard password:` in `docker compose logs bot`. |

---

## 11. Folder layout

```text
.
├── app/
│   ├── core/         settings from .env, login check, text matching, phone helpers, locks
│   ├── bot_texts/    built-in command words and default reply texts in Arabic and English
│   ├── database/     SQLite tables, settings storage, defaults for a new bot
│   ├── messages/     receives WAHA events and sends each message to the right feature
│   ├── whatsapp/     talks to WAHA: sends messages and media, reads groups and sessions
│   ├── dashboard/    web server routes (api/) and the dashboard page files (web/, page.py)
│   └── features/     one folder per feature:
│                     custom_commands, downloads, group_alerts,
│                     group_mentions, help_menu, media_storage, moderation,
│                     scheduled_messages, stickers, summaries, transcription
├── docker/           Dockerfile and small server for the YouTube login browser
├── scripts/          reset_password.py, patch_waha_sound_stickers.py, eval_transcription.py
├── tests/            pytest tests
├── docs/             the pictures on this page
├── docker-compose.yml  services: waha, bgutil, yt-browser, bot
├── Dockerfile        image of the bot (Python, ffmpeg, Deno, picture model)
├── requirements.txt  Python packages
├── .env.example      example settings; copy it to .env
├── run_server.py     starts the bot without Docker
└── gunicorn.conf.py  web server worker settings
```

### Run the tests

The tests use their own temporary database, so your real data is not changed. Install the program packages, then pytest (the test suite does not need pytest-asyncio):

```bash
pip install -r requirements.txt
pip install pytest
python -m pytest -q
```

---

## 12. Privacy

**Stays on your computer or server:**

- The SQLite database (`bot_database.db`), settings, custom commands, scheduled messages, blacklist, mention lists and saved media files.
- WhatsApp login sessions, YouTube login profile and cookie files, and the `.env` file.
- Incoming and outgoing WhatsApp messages are handled by your own bot and your own WAHA instance on your computer or server. Messages still pass through WhatsApp's servers as usual, the same way WhatsApp Web does.

**Sent to Google Gemini (only when you use a feature that needs it, with your own API key):**

- Voice transcription sends the audio of the voice note or audio file you ask to transcribe.
- Smart summaries send the text of the message, the transcript of the audio or video, the image, or still pictures from the video (and its transcript when there is speech) that you ask to summarize.
- X (Twitter) downloads send the text of the post to Gemini to check its language and translate it to English when needed. Text that is only Arabic is not sent.

If you do not use these features, or no Gemini key is set, this content is not sent to Gemini.

**Sent to download sites:**

- When someone asks to download a video, your server contacts the video site (YouTube, Instagram, X or TikTok) and sends the link. TikTok downloads may also contact the public service `tikwm.com` as a fallback. Those sites see your server's network address, as any website visit does.

## 13. Licence

[MIT](LICENSE): you may use, change and share this code. Keep the licence file with it. It comes without any guarantee. The fonts and Alpine.js in `app/dashboard/web/vendor` have their own licences next to them.
