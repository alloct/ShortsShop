# Compliance notes for review

Not legal advice. This lists what was checked, what was decided and what is still unclear.
Sources were read on 30 December 2026.

## YouTube

| Topic | What the policy says | What the app does | Status |
|---|---|---|---|
| Quota | 100 searches a day, reset at midnight Pacific | Saved budget of 80, retries included | Clear |
| Derived metrics | [Policy III.E.4](https://developers.google.com/youtube/terms/developer-policies) forbids new metrics made from API data. The [guide](https://developers.google.com/youtube/terms/developer-policies-guide) lists some simple sums as acceptable | Follows the stricter rule: no calculations. Figures, order and dates from YouTube never affect a score | Clear |
| Storage | Delete or refresh within 30 days | Deletes after 28 days at the start of every run | Clear while the app runs. If it is switched off, old data stays until the next run or until the data folder is deleted |
| Combining data | The guide says not to "merge or combine YouTube API data with any other data" | Links a video to news only when both name the same game. YouTube data stays separate and labelled. A YouTube match does count as one independent source in our score | **Unclear** |
| Content type | Don't "infer or estimate the content category/type" of a video | Asks the API for the Gaming category, and looks for game names in titles | **Unclear** |
| Discord posts | The 30-day limit covers stored data. Posts stay in Discord | Posts include YouTube titles and figures, and stay up. Figures are as returned. Titles are cut at 100 characters, and symbols that would break a Discord link are swapped for lookalikes | **Accepted by the project owner, not resolved.** Alternatives: post links only, or delete posts after 28 days |
| Sending data to an AI provider | No clause found that names this. Rules on disclosure and redistribution may apply | Off by default (`share_youtube_with_ai`). If turned on: titles and publish times only, never figures or channel names | **Unclear** |
| Branding | The [guidelines](https://developers.google.com/youtube/terms/branding-guidelines) ask for a YouTube logo or icon next to YouTube content, linking back to YouTube | Discord text can't hold a clickable logo beside each link, so every YouTube link is labelled "YouTube:" in words | **Unclear.** Words may not be enough |
| Privacy policy | Users must accept one before using the app | Setup asks for agreement to PRIVACY.md and the YouTube terms. The app refuses to run until `accepted_terms` is true | Clear |

## News feeds

Only headlines, links and dates are kept, never article text.

**On by default.** All four worked when tested. No ban on this use was found, but the terms
could not be fully confirmed:

| Feed | Terms |
|---|---|
| Gematsu | No terms page found |
| GamingOnLinux | No terms page found. The feed says "do not reproduce without consent" |
| Massively OP | Terms page blocked our request, so **not read** |
| Xbox Wire | Microsoft's terms page blocked our request, so **not read** |

**Left out:**

| Feed | Why |
|---|---|
| IGN, Eurogamer, Rock Paper Shotgun, VG247 | Ziff Davis terms ban using content for data analysis or in operating any software, including AI |
| Polygon | Valnet terms ban automatic downloading and use in developing software |
| PlayStation Blog | Terms ban automated access and text or data mining |
| Nintendo Life, Push Square | Terms ban storing content in another retrieval system |
| Kotaku | Terms ban automated systems |
| PC Gamer, GamesRadar, GameSpot, Destructoid, Siliconera | Terms could not be read |

## Twitch

The [developer agreement](https://legal.twitch.com/legal/developer-agreement/) limits caching to
24 hours and bans sharing Twitch data, or insights from it, with third parties without written
permission.

- Off by default, and skipped if there are no credentials.
- Nothing is saved, so there is no Twitch history and no Twitch spike detection.
- Figures and clips appear only in the terminal, during `run-once`. A test checks that they never
  reach the database, the AI request, the Discord message or the logs.
- **Unclear:** a game in Twitch's top 20 gets 1 extra ranking point. That can affect which stories
  are chosen, and so could be seen as an "insight" that is indirectly shared. To avoid the question
  entirely, leave Twitch off.

## Steam

[Terms](https://steamcommunity.com/dev/apiterms) allow distributing Steam data to end users, up to
100,000 calls a day. The default list uses about 550 a day.

- The "most played" endpoint isn't in Valve's documentation, so it isn't used. The app checks an
  editable list of games with the documented player-count endpoint. A surprise hit that isn't on
  the list is only noticed through news or YouTube.
- Valve's docs now show a partner address for the player-count endpoint. The public address
  (`api.steampowered.com`) still lists and answers it without a key, so that is what the app uses.
- Player counts and official headlines go to the AI and to Discord. No Steam user data is
  collected.
