# Telegram bot

Send the bot a TikTok, Facebook or Instagram link and it replies with the video. TikTok
videos come without the watermark. Only people you list can use it.

## Where to run it

TikTok only shows some videos in certain countries, and it goes by where the bot runs.

- **On your Mac:** gets whatever TikTok shows where you are. Works only while the Mac is
  awake. Telegram keeps new links for up to 24 hours, so the bot catches up afterwards.
- **On Render:** always available, but can't get videos that are locked to other countries.

Only one of them can receive messages at a time. The one you set up last takes over.

They can also work together: see [Let the copies help each other](#let-the-copies-help-each-other).

## Run it on your Mac

1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token.
2. Install the project, if you haven't already:

   ```bash
   python3 -m venv --clear .venv
   ```

   ```bash
   .venv/bin/python -m pip install -e .
   ```

3. Start the bot, now and at every login. Use your own Telegram ID, or `0` if you don't know
   it yet. The command asks for the token and keeps it in your Keychain:

   ```bash
   .venv/bin/python -m bot.mac install --allow 0
   ```

4. If you used `0`, send the bot any message. It replies with your ID. Run step 3 again with it.

Its log is `~/Library/Logs/tiktok-telegram-bot.log`. After changing the code or updating
`yt-dlp`, run step 3 again to restart it. To remove it:

```bash
.venv/bin/python -m bot.mac uninstall
```

## Settings on Render

Never commit them or paste them into a chat.

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The token @BotFather gives you. Store it as a secret. |
| `ALLOWED_USER_IDS` | Your own Telegram ID. The first ID is the owner. Empty means nobody. |
| `COPY_NAME` | Optional. Shown under each video as "Sent by: …", such as `US`. |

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

## Let other people in

Only the owner can do this, from their own chat with the bot. The owner is the first ID in
`ALLOWED_USER_IDS`.

| Send | What it does |
|---|---|
| `/people` | Shows everyone who has access |
| `/add 123456789 Ahmed` | Gives someone access. The name is only for you. |
| `/remove Ahmed` | Takes it away. An ID works too. |

To get someone's ID, ask them to message the bot. It replies with their ID.

The list is kept in a pinned message in your chat with the bot, so it survives restarts. Keep it
pinned: if you unpin or delete it, the people you added lose access when the bot restarts. You
always keep yours. If you pin something else on top, the bot moves the list up again, or asks you
to unpin the other message.

Other IDs in `ALLOWED_USER_IDS` also have access, but `/remove` can't take it away from them.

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

### Let the copies help each other

One hosted copy receives every link. When it can't get a video, it asks the others in turn:

1. **Another hosted copy,** such as one in a different region. On the copy that receives the
   links, add the setting `FALLBACK_URL` with the other copy's address, such as
   `https://your-other-bot.onrender.com`.
2. **Your Mac.** Give it the address of the copy that receives the links:

   ```bash
   .venv/bin/python -m bot.mac install --helper-for https://your-bot-address.onrender.com
   ```

Use either one or both. The copy that gets the video sends it straight to the chat. All copies
must use the same bot token, which is also how they recognise each other. Give each hosted copy
its own `COPY_NAME`, and every video says which one sent it. A Mac uses its model name, such as
"Mac mini".

Good to know:

- If the Mac is off, the bot carries on without it.
- A sleeping hosted copy needs about a minute to wake up, so its turn can take that long.
- The Mac checks in all the time, which keeps the hosted copy awake. That uses up to 744 of the
  750 free hours Render gives each workspace a month. A second copy uses some too whenever it
  wakes up. If they run out, Render pauses all your free services until the next month.
- Photo posts and videos over 50 MB aren't passed on, because no copy can send them.
- Facebook and Instagram videos skip the other hosted copies and go straight to your Mac. Those
  sites refuse because a post needs a login, which is the same from every country.

### Other hosts

Any host that runs Python and offers HTTPS works. Install with `pip install .` and start it
with `uvicorn bot.app:app --host 0.0.0.0 --port $PORT`.

Vercel was tested on 2026-12-31 and TikTok answered from there. It wasn't chosen because its
fair-use page lists "Scrapers" and "Proxies" under "Never fair use".

## Limits

- Videos up to 50 MB, which is Telegram's limit for bots.
- Facebook and Instagram posts that need a login can't be downloaded. That includes private
  posts, stories, many group posts, and age-restricted videos.
- The HD version of some Facebook videos uses a newer format that older phones may not play.
- Photo posts and private videos can't be downloaded. Region-locked videos only work if the
  bot runs in a country where TikTok shows them.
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
then run step 5 again. On a Mac, run its step 3 again.
