# shorts-scout

Finds timely gaming Shorts ideas from official APIs and news feeds, and (soon) posts the best
ones to your Discord.

**Status: in development.** Collecting, ranking, the demo and the dry run work. AI judging and
Discord posting come next. The full beginner guide arrives with the setup wizard.

## Try it (developers)

Needs [uv](https://docs.astral.sh/uv/).

```
uv run shorts-scout demo
```

For a real dry run, copy `config/config.example.yaml` to `config/config.yaml` and
`config/.env.example` to `config/.env`, add your YouTube key, then:

```
uv run shorts-scout run-once --dry-run
```

Checks: `uv run pytest` and `uv run ruff check .`

Uses YouTube API Services. By using this app you agree to the
[YouTube Terms of Service](https://www.youtube.com/t/terms). See also the
[Google Privacy Policy](https://policies.google.com/privacy).

MIT licensed. Not affiliated with YouTube, Twitch, Steam, Discord or any AI provider.
