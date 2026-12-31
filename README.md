# shorts-scout

Finds timely gaming Shorts ideas from official APIs and news feeds, and posts the best
ones to your Discord.

**Status: in development.** It works end to end, but setup is manual for now. Docker, the setup
wizard and the full beginner guide are still to come.

## Try it (developers)

Needs [uv](https://docs.astral.sh/uv/).

```
uv run shorts-scout demo
```

For real use:

1. Copy `config/config.example.yaml` to `config/config.yaml`, and `config/.env.example` to
   `config/.env`.
2. In `.env`, add your YouTube key, AI key and Discord webhook.
3. In `config.yaml`, set your games and profile, and choose an AI model (`ai.model`).

```
uv run shorts-scout run-once --dry-run   # prints ideas, posts nothing
uv run shorts-scout run-once             # one real run
uv run shorts-scout run                  # keeps running every 3 hours
```

Steam player counts need about 5 days of history before unusual rises can be spotted, so leave
`run` going. Steam needs no key. Twitch is optional and off by default.

You can edit what the AI is told in `config/judge_prompt.md`. See [PRIVACY.md](PRIVACY.md) for
what is sent where.

Checks: `uv run pytest` and `uv run ruff check .`

Uses YouTube API Services. By using this app you agree to the
[YouTube Terms of Service](https://www.youtube.com/t/terms). See also the
[Google Privacy Policy](https://policies.google.com/privacy).

MIT licensed. Not affiliated with YouTube, Twitch, Steam, Discord or any AI provider.
