# Telegram bot

Send the bot a TikTok link and it replies with the video, without the watermark. Only
people you list can use it.

## Settings

Set these where the bot is hosted. Never commit them or paste them into a chat.

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The token @BotFather gives you. Store it as a secret. |
| `ALLOWED_USER_IDS` | Telegram user IDs, separated by commas. Empty means nobody. |

## Go live on Render

1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token.
2. Push this project to GitHub.
3. On [render.com](https://render.com), choose **New > Blueprint** and pick the repository.
   Render reads `render.yaml` and asks for the two settings above. Paste the token and put
   `0` for the user IDs for now.
4. When it's live, open the address Render shows. It should say `{"status":"ok"}`.
5. On your computer, install the project if you haven't already:

   ```bash
   python3 -m venv --clear .venv
   ```

   ```bash
   .venv/bin/python -m pip install -e .
   ```

   Then connect Telegram. This asks for the token without showing it:

   ```bash
   .venv/bin/python -m bot.set_webhook https://your-bot-address.onrender.com
   ```

6. Send your bot any message. It replies with your Telegram ID.
7. In Render, put that ID in `ALLOWED_USER_IDS`, save, and send the bot a TikTok link.

To let someone else in, ask them to message the bot and send you the ID it shows them.

### Check that TikTok answers Render

After your first few videos, open **Logs** in Render and look for "Asking the backup service,
because TikTok failed". If it appears for every video, TikTok is refusing Render, and all your
links are going to tikwm.com instead.

### Render's free plan

- It sleeps after 15 minutes without messages, so the next one takes about a minute longer.
  The $7 a month plan stays awake.
- It includes 5 GB of traffic a month, roughly a thousand typical videos. Past that, Render
  pauses all your free services until the next month unless a card is on file.
- Its rules forbid copyright violations and bypassing access restrictions, and it can pause
  free services with unusually heavy traffic.

### Other hosts

Any host that runs Python and offers HTTPS works. Install with `pip install .` and start it
with `uvicorn bot.app:app --host 0.0.0.0 --port $PORT`.

Vercel was tested on 2026-12-31 and TikTok answered from there. It wasn't chosen because its
fair-use page lists "Scrapers" and "Proxies" under "Never fair use".

## Limits

- Videos up to 50 MB, which is Telegram's limit for bots.
- Photo posts, private videos and region-blocked videos can't be downloaded.
- The bot sends the format that plays on the most devices, which can be a lower
  resolution than `tiktok-dl` saves.
- If TikTok refuses the request, the link is sent to tikwm.com, a third-party service.
- Now and then a video may arrive twice, if Telegram repeats a message.

## When downloads stop working

TikTok changes often and `yt-dlp` is updated to match. Raise its version in
`pyproject.toml` and redeploy. For the command line:

```bash
pip install --upgrade yt-dlp
```

## Changing the token

If the token leaks, send `/revoke` to @BotFather. Update `TELEGRAM_BOT_TOKEN`, redeploy,
then run step 5 again.
