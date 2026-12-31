# Privacy

shorts-scout runs on your own computer with your own keys. There is no central server, no
tracking, and the authors receive nothing.

It uses YouTube API Services. By using it you agree to the
[YouTube Terms of Service](https://www.youtube.com/t/terms). Google's handling of data is covered
by the [Google Privacy Policy](https://policies.google.com/privacy).

## What is stored on your computer

| Data | Kept for |
|---|---|
| YouTube video titles, links, channel names, lengths and figures | At most 28 days by default, never more than 29 |
| News headlines, links and dates | The same |
| Steam player counts for the games you track | The same |
| Ideas waiting to be posted | Until posted, or until they are out of date |
| Counts of API requests, failures and run times | Counts are cleared within days. The rest stays until you delete the app's data |

Clean-up happens at the start of each run. If you stop using the app, delete its data with
`docker compose down --volumes`, because nothing is cleaned up while it is switched off. Your keys are in `config/.env`.

The app does not sign in to anyone's YouTube account or collect data about its users.

## What is sent, and to whom

**Your AI provider** (whichever you choose in `config.yaml`) receives:
- your creator profile: games, format, tone, footage, past hits and flops, topics to avoid
- news headlines, the outlet's name and publish times
- Steam player counts and official game news headlines
- **only if you turn on `share_youtube_with_ai`:** YouTube video titles and publish times

It never receives YouTube figures, channel names, links, your other keys or your Discord webhook.

- **OpenRouter** is a middleman. It passes your request to whichever company hosts the model you
  chose, and that company's own data policy applies too. Some hosts, especially for free models,
  may keep or train on what you send. You can limit this in OpenRouter's
  [privacy settings](https://openrouter.ai/settings/privacy), or by adding
  `extra_body: {provider: {data_collection: deny}}` under `ai` in `config.yaml`.
- **Ollama and LM Studio** run on your own computer, so with a local model nothing goes to an AI
  company.
- **Every other option** sends the request straight to that company, under its own policy.

**Discord** receives the finished ideas with source links, and YouTube titles, channel names and
figures for any linked videos. Posts stay in your channel until someone deletes them.

**Twitch** is off by default. If you turn it on, Twitch sees which games you look up. Its data is
never saved, sent to the AI or posted.

**YouTube** receives your search queries. **Steam** sees which games you track. **News sites** see a normal feed request from your
internet address.
