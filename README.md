# shorts-scout

Finds timely ideas for gaming Shorts and posts the best ones to your Discord.

Every 3 hours it checks recent popular gaming videos on YouTube, gaming news, and Steam player
counts. It works out what's unusual or getting attention, then asks an AI to pick up to three ideas
that suit **your** games, style and footage. If nothing fits, it stays quiet.

It runs on your own computer with your own keys, and it can run for free.

**A post looks like this:**

> **I found the secret room in Blockhaven's sunken city**
>
> **First 2 seconds**
> Say: "There's a room in the new update that isn't on the map."
> Show: Diving straight at a wall that opens
>
> **Outline**
> `0-2s` Swim at the wall and pass through it
> `2-10s` Show the way there from the nearest landmark
> `10-20s` Reveal the room and what is inside
> `20-26s` Ask viewers what they think it is for
>
> **Footage needed**
> • Your own capture of the route and the room
>
> **Why now**
> The underwater update just went live and two outlets are covering it.
>
> **Stays relevant for** about 36 hours
>
> **Confidence** High: One of your games, with several sources agreeing.
>
> **Sources**
> • Demo Gaming News: Blockhaven update adds underwater cities
> • YouTube: This Blockhaven trick breaks the new update

(That example is made up. It's what the built-in demo shows.)

## Contents

[Quick start](#quick-start) · [Getting each key](#getting-each-key) ·
[AI options: cost and privacy](#ai-options-cost-and-privacy) · [Tuning](#tuning) ·
[Troubleshooting](#troubleshooting) · [Updating](#updating) · [Uninstalling](#uninstalling) ·
[For developers](#for-developers)

## Quick start

You don't need to know Docker. It's a free tool that runs apps in a sealed box, so you don't have
to install anything else.

### 1. Install Docker

- **Windows:** install [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/),
  restart if it asks, then open it and wait until it says it's running.
- **Mac:** install [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/),
  choosing the version for your chip (Apple or Intel), then open it.
- **Linux:** install [Docker Engine](https://docs.docker.com/engine/install/) with the Compose
  plugin, and follow
  [these steps](https://docs.docker.com/engine/install/linux-postinstall/) to use it without `sudo`.

### 2. Download shorts-scout

On the project's GitHub page, press **Code**, then **Download ZIP**, and unzip it somewhere you'll
find again. If you use git, clone it instead:

```
git clone https://github.com/alloct/ShortsShop.git
```

### 3. Open a terminal in that folder

The folder is the one that contains `compose.yaml`.

- **Windows:** open the folder in File Explorer, click the address bar, type `powershell` and press
  Enter.
- **Mac:** right-click the folder in Finder and choose **New Terminal at Folder** (it may be under
  **Services**).
- **Linux:** right-click inside the folder and choose **Open in Terminal**, or use `cd`.

### 4. Build it and look at the demo

```
docker compose build
docker compose run --rm shorts-scout demo
```

The first command takes a few minutes the first time. The demo needs no keys.

### 5. Run setup

```
docker compose run --rm shorts-scout setup
```

It asks about your games and style, tells you where to get each key, and tests each one. It also
posts a test message to your Discord. Nothing is saved until the end. When you paste a key, nothing
appears on screen. That's normal: paste, then press Enter.

### 6. Start it

```
docker compose up -d
```

It now runs in the background and starts again whenever Docker does. On Windows and Mac, turn on
**Start Docker Desktop when you sign in** in Docker Desktop's settings, and remember that it only
works while the computer is awake.

To check that everything is healthy:

```
docker compose run --rm shorts-scout doctor
```

**What to expect:** some days bring no ideas, and that's intended. Steam trends need about 5 days
of history first. Urgent ideas arrive straight away, and the rest come in one daily digest.

## Getting each key

Setup shows these steps too. Treat keys like passwords.

### AI: OpenRouter (recommended)

One key gives access to many AI models, including free ones.

1. Sign up at [openrouter.ai](https://openrouter.ai).
2. Open [Keys](https://openrouter.ai/settings/keys), create one and copy it.
3. In setup, choose **openrouter** and paste the key. Setup then shows the current model list, and
   can narrow it to free models with structured output, which are the most reliable here.

Free models are limited to 50 requests a day, or 1,000 once you've bought 10 credits. shorts-scout
normally makes 8 a day and never more than 40.

### YouTube (free)

1. Open the [Google Cloud console](https://console.cloud.google.com) and create a project.
2. Search for **YouTube Data API v3** and press **Enable**.
3. Go to **APIs & Services > Credentials > Create credentials > API key**.
4. Edit the key, and under API restrictions allow only the YouTube Data API v3. Copy the key.

Use one project of your own. Making extra projects to get more quota breaks YouTube's rules.

### Discord (free)

1. Open the settings of the channel you want ideas in (the gear icon).
2. Go to **Integrations > Webhooks > New Webhook**.
3. Press **Copy Webhook URL**. You need the Manage Webhooks permission.

Anyone with this address can post in the channel. If it leaks, delete the webhook and make another.

### Twitch (optional, free)

Twitch only nudges the ranking and appears in your terminal, so most people can skip it.

1. Turn on two-factor sign-in for your Twitch account.
2. In the [developer console](https://dev.twitch.tv/console/apps), register an application with
   `https://localhost` as the redirect URL.
3. Copy the Client ID, then press **New Secret** and copy that too.

Steam and the news feeds need no key.

## AI options: cost and privacy

The AI gets your creator profile, headlines and Steam counts, plus YouTube titles if you allow it.
[PRIVACY.md](PRIVACY.md) has the full list. Prices and policies change, so check the service's site.

| Option | Cost | Who sees the data |
|---|---|---|
| **openrouter** (default) | Free models available, others pay per use | OpenRouter, **and** whichever company hosts the model you pick. Some free hosts may keep or train on it |
| **ollama**, **lmstudio** | Free, but needs a capable computer | Nobody. It stays on your computer |
| **gemini** | Has a free tier, others pay per use | Google. On the free tier it may be used to improve Google's products. Google's terms require the paid tier for apps offered to users in the EEA, Switzerland or the UK |
| **groq** | Has a free plan, others pay per use | Groq |
| **mistral**, **deepseek**, **openai**, **anthropic** | Check the service's pricing page | That company |
| **custom** | Depends | Whoever runs it |

A ChatGPT or Claude subscription can't be used here. Those are separate from API keys.

### Local models

Start the model server first, choose `ollama` or `lmstudio` in setup, and type or pick a model you
have downloaded. Inside Docker, the app finds your computer automatically.

- **Ollama on Windows or Mac:** normally works as it is.
- **Ollama on Linux:** it only listens to the computer itself by default, so set
  `OLLAMA_HOST=0.0.0.0:11434` ([how](https://docs.ollama.com/faq)). Use a firewall so that other
  devices can't reach it.
- **LM Studio:** start its server. If the app can't connect, turn on **Serve on Local Network**.

Small models often struggle with the format. If `doctor` passes but ideas are poor, try a larger one.

## Tuning

Settings are in `config/config.yaml`, with an explanation beside each one. After changing them, run
`docker compose restart`. To see the effect without posting anything:

```
docker compose run --rm shorts-scout run-once --dry-run
```

This uses real quota. It shows every candidate, its score and the reason.

- **Too few ideas:** add games to `my_games`, add news feeds, or lower `detect.min_score` to 1.
  Allowing `ai.share_youtube_with_ai` helps most, but read [COMPLIANCE.md](COMPLIANCE.md) first.
- **Choosier or less choosy:** set `creator.pickiness` to `relaxed`, `balanced` or `strict`.
- **Too many, or too generic:** raise `detect.min_score`, and fill in `past_hits`, `past_flops` and
  `avoid`. Specific examples work best.
- **Ideas you can't make in time:** set `creator.turnaround_hours` honestly. Anything that would be
  out of date by then is dropped.
- **Change how the AI thinks:** edit `config/judge_prompt.md`. It's plain English.
- **Track another Steam game:** add a line under `known_games` with the number from its store page
  address, such as `- {name: Factorio, steam_appid: 427520}`.
- **Add a news feed:** add its name and RSS address under `rss.feeds`. Check that the site's terms
  allow it. Several big sites don't, which is why they aren't included.

### Run it now

```
docker compose run --rm shorts-scout run-once
```

This does a full run and posts every idea to Discord straight away, including any waiting for the
digest, even in quiet hours. If there are no ideas, it tells you why. Scheduled runs still use the
digest.

## Troubleshooting

Start with `docker compose run --rm shorts-scout doctor`. It says what's wrong and how to fix it.
To see what the app has been doing, run `docker compose logs --tail 50`.

| Problem | Fix |
|---|---|
| `Cannot connect to the Docker daemon` or `failed to connect to the docker API` | Docker isn't running. Open Docker Desktop and wait a minute |
| `no configuration file provided` | The terminal is in the wrong folder. Go to the one with `compose.yaml` |
| No ideas for days | Often normal. Try the dry run, and see [Tuning](#tuning) |
| `rejected the key` or `rejected the API key` | Run setup again and paste a new key |
| `out of credits` | Add credits, or choose a free or local model in setup |
| `model ... wasn't found` | Models get retired. Run setup again and pick another |
| `Couldn't reach the AI service` with a local model | Check that it's running, then see [Local models](#local-models) |
| `limiting requests` | The service is busy. The app waits and retries. A backup model helps |
| Two copies of a post | Rare. Happens if the connection drops while posting |

**Permission denied, or "I can't write to /config" (Linux only).** The app runs as user 1000. If
`id -u` shows another number, run this once in the project folder, then try again:

```
printf 'SCOUT_UID=%s\nSCOUT_GID=%s\n' "$(id -u)" "$(id -g)" > .env
```

If you are signed in as root, run `chown -R 1000:1000 config` instead, so the app doesn't have to
run as root.

## Updating

If you used git:

```
git pull
docker compose up -d --build
```

If you downloaded the ZIP, download the new one and unzip it over the same folder. Your
`config/config.yaml`, `config/.env` and saved data aren't in the ZIP, so they stay. If you edited
`config/judge_prompt.md`, copy it somewhere first. Then run `docker compose up -d --build`.

## Uninstalling

In the project folder:

```
docker compose down --volumes --rmi all
```

This stops the app and permanently deletes its collected data. Then delete the folder, which holds
your keys. Finally, delete the YouTube and AI keys on their websites, and the webhook in Discord.

To pause it without deleting anything, use `docker compose stop`, and `docker compose start` to
continue. Data isn't cleaned up while it's stopped, so don't leave it paused for weeks.

## For developers

Needs [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run pytest
uv run ruff check .
uv run shorts-scout demo
```

Each run goes: **collect** (`sources/`) → **detect** (`detect.py`, `spikes.py`, no AI) → **judge**
(`judge.py`, `ai/`) → **deliver** (`deliver.py`, `discord.py`). `scheduler.py` repeats it, and
everything saved goes through `storage.py`.

### Add a source

1. Create `src/shorts_scout/sources/yours.py` with a class that has a `name`, an `enabled(ctx)` and
   a `collect(ctx)`. `rss.py` is a short example.
2. Return `Collected(items=[...])`. Raise `SourceError` with a plain-English message if it fails.
   The rest of the run carries on.
3. Add it to `ALL_SOURCES` in `sources/__init__.py`, and add its settings to `config.py`.
4. Use `fetch()` from `http.py` for retries and safe error messages. If the service's terms limit
   sharing, return `notes` instead of `items`: they stay on the user's computer.

Use official APIs or feeds only, never scraping.

### Add an AI adapter

You rarely need one, because the `custom` preset works with any OpenAI-compatible service.

1. Create `src/shorts_scout/ai/yours.py` with a class that lists its `levels` and has a
   `complete()` that makes exactly one request. `anthropic.py` is a short example.
2. Turn failures into `AIError` with the right `Kind`. `post()` in `base.py` does most of this.
3. Add it to `ADAPTERS` in `ai/__init__.py`, and its name to `AISettings.adapter` in `config.py`.

Retries, fallbacks, request limits and checking the answer are handled for you.

## Legal

[MIT licensed](LICENSE).

shorts-scout uses YouTube API Services. By using it, you agree to the
[YouTube Terms of Service](https://www.youtube.com/t/terms). See also the
[Google Privacy Policy](https://policies.google.com/privacy), this app's [PRIVACY.md](PRIVACY.md),
and [COMPLIANCE.md](COMPLIANCE.md) for open questions about the services' rules.

Not affiliated with or endorsed by YouTube, Google, Twitch, Steam, Valve, Discord or any AI
provider. Data comes "as is", without any guarantee. Ideas are written by AI and can be wrong, so
check the facts before you post.
