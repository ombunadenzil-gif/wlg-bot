# Whole Lotta Gaming HQ Bot v1

Free gaming news bot. GitHub runs it every 30 minutes, even when your
phone is off. It sends ready posters and captions to your private
Discord. You check, then you post. It never posts to Instagram by itself.

## What v1 does

- Checks IGN, GameSpot, Eurogamer, Polygon, PC Gamer and Kotaku RSS feeds
- Scores stories: big games, leaks, free games, delays and drama score highest
- Makes an original WLG poster: black, purple and green, logo top left,
  category badge top right, big headline at the bottom
- Writes the caption in the right style: confirmed, rumour, leak, launch,
  update, delay, drama, esports, competition or free game
- Sends poster + copy-paste caption + source link to Discord
- Sends one original meme per day around 19:00 Kenya time
- Sends occasional clip alerts to review. It does not repost clips raw.
  You add commentary, credit the streamer, and follow campaign rules.

Important honesty note: the AI poster examples we generated are design
mockups. This bot makes clean template posters with code, because that is
free and legal. No copied news photos are used. Later we can add legit
press-kit or stock images as backgrounds to level the look up.

## Setup

### 1. Create the GitHub repo

Create a new repository called `wlg-bot`.

Use a **public** repo for free unlimited GitHub Actions minutes.
The code being public is fine. Your Discord webhook stays private
because it lives in GitHub Secrets, never in the code.

Upload all files from this folder, keeping the structure:

```text
main.py
requirements.txt
seen.json
README.md
.github/workflows/bot.yml
```

### 2. Create Discord webhooks

In your private Discord server, for each channel you want:

Channel settings -> Integrations -> Webhooks -> New Webhook -> Copy URL

Suggested channels: `#ready-posters`, `#ready-memes`, `#clip-alerts`.
You can also use one channel and one webhook for everything at first.

Never share a webhook URL publicly. Anyone with it can post to your channel.

### 3. Add GitHub Secrets

In the repo: Settings -> Secrets and variables -> Actions ->
New repository secret.

Add:

- `DISCORD_WEBHOOK_POSTERS` = webhook for #ready-posters (required)
- `DISCORD_WEBHOOK_MEMES` = webhook for #ready-memes (optional)
- `DISCORD_WEBHOOK_CLIPS` = webhook for #clip-alerts (optional)

Optional ones fall back to the posters webhook if you skip them.

### 4. Test first, safely

Repo -> Actions tab -> WLG Bot -> Run workflow.
Leave **dry_run** ticked. This makes posters but sends nothing to Discord.
Open the finished run and download the `wlg-posters` artifact to see them.

### 5. Go live

Run workflow again with **dry_run unticked**.
Check Discord. If the poster arrives, you are live.
After that it runs by itself every 30 minutes.

GitHub schedules can be delayed a few minutes. That is normal and free.

## Editing the bot

Open `main.py` and look for `EDIT ME`:

- `FEEDS` = news sources
- `BIG_TOPICS` = games and topics that boost score, plus hashtags
- `MEME_TEXTS` = your meme lines
- `QUESTIONS` = comment questions per category

Change `MAX_POSTS_PER_RUN` in `.github/workflows/bot.yml` if Discord
gets too busy or too quiet. Start with 2.

## Legal rules built in

- Rumours are labelled RUMOUR and "not confirmed" in poster and caption
- Leaks say the developer has not confirmed the details
- Drama captions say "according to reports"
- Every Discord message includes the source link for you to verify
- Posters are original templates, no copied article photos
- Clip alerts are links to review, never raw reposts

Always verify before posting. If a story looks wrong, delete it and move on.

## Troubleshooting

- **No Discord message**: check the secret name is exactly
  `DISCORD_WEBHOOK_POSTERS`, then check the Actions log.
- **Run succeeded but no poster**: no fresh story scored high enough,
  or all stories were already seen. Wait for the next run.
- **Duplicate stories**: make sure the workflow can commit `seen.json`.
  Repo Settings -> Actions -> General -> Workflow permissions ->
  Read and write permissions.
- **Private repo instead**: free Actions minutes are limited.
  Change the cron in `bot.yml` to hourly: `7 * * * *`.


## Picture mode (v1.1)

The bot now looks for a legit picture before making each poster:

1. Specific topic first, for example GTA, Fortnite, Minecraft, PlayStation or Xbox.
2. Only CC0 and Public Domain Mark images from Openverse are auto-used.
3. If no specific picture passes, it tries generic gaming stock from Pexels when a free `PEXELS_API_KEY` secret is added, then generic Openverse CC0/public-domain images.
4. If nothing safe and relevant is found, it uses the original WLG template. It never scrapes the news article photo.

Discord shows the image provider, licence, creator and image page. Picture posts are marked **YELLOW** because you should check the picture actually matches the story before posting. Template posts stay **GREEN**.

Optional: add a free Pexels API key as a GitHub secret named `PEXELS_API_KEY` for cleaner generic gaming backgrounds. To turn pictures off, set `IMAGE_MODE` to `off` in the workflow.


## Exact WLG logo (v1.2)

The poster logo is the exact owner-supplied circular purple/green WLG logo in `assets/logo.png`. The bot pastes that file at the top left of every poster. It does not redraw a random WLG text badge. Keep the `assets` folder when uploading to GitHub.
