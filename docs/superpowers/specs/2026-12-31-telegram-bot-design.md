# Private Telegram bot for TikTok downloads: design and build plan

Approved in conversation on 2026-12-31.

## Intent

Send a TikTok link to a Telegram bot and get the video back without a watermark.
Private: only the owner and the people they list can use it.

**Goals:** a reliable downloader, a private bot, and code that can run on any host.
**Not goals:** a public service, photo posts, a database, a queue, a web page.
**Would make it a failure:** strangers using it, the bot token leaking into logs, or
being tied to a host whose rules it may break.

## What testing showed

- The original script's two direct TikTok methods fail. Only tikwm (a third party) worked.
- `yt-dlp` downloads directly from TikTok, with no extra packages. Tested from a Mac only.
- tikwm's `play` file was H.264. Its `hdplay` file is sometimes HEVC.
- From Vercel (US East), TikTok and tikwm both answered: 4 of 5 test videos, 1-5 seconds
  each. The fifth is blocked from the Mac too.
- From Vercel, one version of one video always arrived as a 20-byte stub marked as
  successful. Every file is now checked, and other versions are tried.
- Vercel's fair-use page lists "Scrapers" and "Proxies" under "Never fair use".

## Approaches considered

1. **yt-dlp first, tikwm as backup (chosen).** Direct from the source, with a second path.
2. tikwm only. Simplest, but one outside service sees every link and can disappear.
3. Repair the hand-written TikTok code. It would break again with each TikTok change.

For delivery, the bot downloads the file and uploads it to Telegram (50 MB limit).
Passing Telegram a link instead is capped at 20 MB and depends on short-lived links.

## Decisions

- **Links:** find the first TikTok link anywhere in the text. Accept `/video/`, `/photo/`,
  `vm.`, `vt.`, `/t/` and `m.tiktok.com/v/`. Follow short links only within `tiktok.com`.
- **Quality:** the CLI takes the best quality. The bot prefers H.264, which plays on more
  devices, and stays under 50 MB.
- **File names:** at most 100 characters and 200 bytes, so emoji titles always save.
- **Access:** Telegram user IDs in `ALLOWED_USER_IDS`. Anyone else is told only their own
  ID, which is also how the owner finds the IDs to add. An empty list allows nobody.
- **Webhook check:** Telegram sends a secret header. The secret is derived from the bot
  token, so there is only one secret to manage.
- **Errors:** once a request is authenticated the bot always answers 200, because Telegram
  resends anything else. Repeats are ignored in memory, so a rare duplicate is possible.
- **Token safety:** errors and logs never include Telegram URLs, which contain the token.
- **Hosting:** a plain FastAPI app, `bot.app:app`, that runs on any host. `render.yaml` sets
  it up on Render.

## Files

| File | Responsibility |
|---|---|
| `downloader/utils.py` | Finding links, video IDs, safe file names |
| `downloader/scraper.py` | `TikTokScraper`: video info and downloads, yt-dlp then tikwm |
| `downloader/cli.py` | The `tiktok-dl` command |
| `bot/config.py` | `Settings` from environment variables, derived webhook secret |
| `bot/telegram.py` | `TelegramClient`: the few Telegram calls needed |
| `bot/handler.py` | `Bot.handle(update)`: who may use it and what to reply |
| `bot/app.py` | Web app: `GET /`, `POST /webhook` |
| `bot/set_webhook.py` | One-off command that connects Telegram to the deployed bot |

## Build order (tests first in each)

1. Link finding and file names.
2. Scraper with both methods, size limit, time limit and clear errors. CLI on top.
3. Telegram client and settings.
4. Bot behaviour, web app, webhook command.
5. Live check with real videos, then independent review.
6. Vercel test (passed). Then go live on Render, chosen because of Vercel's fair-use rule.

## Inputs most likely to bite

- A short link that has expired: say so, rather than "invalid link".
- A photo post behind a normal-looking short link.
- A video whose size isn't known until it is downloaded.
- Telegram resending an update while the first is still being handled.
- Messages with no text: stickers, voice notes, forwarded media.
