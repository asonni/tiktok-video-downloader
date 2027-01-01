# TikTok, Facebook and Instagram Video Downloader

Download TikTok videos without the watermark, and public Facebook and Instagram videos, from the command line or through your own private Telegram bot.

## Features

- Download TikTok videos without watermark
- Download public Facebook videos and reels
- Download public Instagram reels and video posts
- Support for multiple URL formats (full URLs, short links), even inside other text
- Progress bar during download
- Video metadata extraction (author, description, duration, resolution)
- Custom output directory and filename options
- Private Telegram bot: send it a link, get the video back ([setup guide](docs/telegram-bot.md))

## Installation

Python 3.11 or newer is required.

### macOS

macOS ships with Python 3.9 (via Xcode Command Line Tools), but it has restricted pip access. Install a newer Python via Homebrew:

```bash
# Install Homebrew (if not installed)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Install Python 3.12
brew install python@3.12

# Clone and set up the project
git clone <repo-url>
cd tiktok-video-downloader

# Create and activate virtual environment
python3.12 -m venv .venv
source .venv/bin/activate

# Install the package and create the tiktok-dl CLI
pip install -e .
```

### Linux / Windows

```bash
# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install the package and create the tiktok-dl CLI
pip install -e .
```

## Usage

### Basic usage

```bash
tiktok-dl "https://www.tiktok.com/@username/video/1234567890"
```

### Without activating virtual environment

If you prefer not to activate the virtual environment, install the package once and then run the tool directly:

```bash
# Create the CLI entry point if you have not installed the package yet
.venv/bin/python -m pip install -e .

# Using the executable directly
.venv/bin/tiktok-dl "https://www.tiktok.com/@username/video/1234567890"

# Or using the virtual environment's Python interpreter
.venv/bin/python -m downloader.cli "https://www.tiktok.com/@username/video/1234567890"
```

### Custom output directory

```bash
tiktok-dl "https://www.tiktok.com/@username/video/1234567890" -o ./videos/
```

### Custom filename

```bash
tiktok-dl "https://www.tiktok.com/@username/video/1234567890" -f my_video
```

### View video info without downloading

```bash
tiktok-dl "https://www.tiktok.com/@username/video/1234567890" --info
```

### Supported URL formats

TikTok:

- `https://www.tiktok.com/@username/video/1234567890`
- `https://vm.tiktok.com/abc123/`
- `https://vt.tiktok.com/xyz789`
- `https://www.tiktok.com/t/abc123`
- `https://m.tiktok.com/v/1234567890.html`

Facebook:

- `https://www.facebook.com/share/r/abc123/` and other share links from the app
- `https://fb.watch/abc123/`
- `https://www.facebook.com/reel/1234567890`
- `https://www.facebook.com/watch/?v=1234567890`
- `https://www.facebook.com/page/videos/1234567890`

Instagram:

- `https://www.instagram.com/reel/abc123/`
- `https://www.instagram.com/p/abc123/` if the post has a video
- `https://www.instagram.com/share/abc123` and other share links from the app

Photo posts, stories and private videos can't be downloaded. Neither can Facebook and Instagram posts that need a login, such as age-restricted videos and posts in private groups.

## Telegram bot

Send the bot a TikTok, Facebook or Instagram link and it replies with the video. Only the Telegram users you list can use it.

[docs/telegram-bot.md](docs/telegram-bot.md) explains how to create the bot and run it, either on your Mac or online with Render. These are the commands you'll need, run from the project folder. The ones that need the bot token ask for it and keep it hidden while you type.

### Run the bot on your Mac

Start it now and at every login. Replace `123456789` with your Telegram ID, or use `0` if you don't know it: the bot then replies to any message with your ID.

```bash
.venv/bin/python -m bot.mac install --allow 123456789
```

To let other people in, see [Let other people in](#let-other-people-in).

See what it has been doing, including every video it sent:

```bash
tail -n 20 ~/Library/Logs/tiktok-telegram-bot.log
```

To stop it, see [Remove the bot from your Mac](#remove-the-bot-from-your-mac).

### Run the bot on Render

Once the bot is deployed, check that it's running. It should answer `{"status":"ok"}`:

```bash
curl https://your-bot-address.onrender.com/
```

Connect Telegram to it. Use the exact address Render shows, because a similar one may belong to someone else:

```bash
.venv/bin/python -m bot.set_webhook https://your-bot-address.onrender.com
```

### Let other people in

Send these to the bot from your own chat. Only you, the first ID in `ALLOWED_USER_IDS` or `--allow`, can use them:

| Send | What it does |
|---|---|
| `/people` | Shows everyone who has access |
| `/add 123456789 Ahmed` | Gives someone access, with a name for you to remember them by |
| `/remove Ahmed` | Takes it away. An ID works too. |

To get someone's ID, ask them to message the bot: it replies with it. The bot keeps the list in a pinned message in your chat. Keep it pinned, or the people you added lose access at the next restart.

### Let them work together

One hosted bot receives every link. When it can't get a video, it asks the others in this order, and the one that gets the video sends it to the chat:

1. **The main bot on Render** tries first.
2. **A second bot on Render,** in another region, tries next.
3. **Your Mac** tries last. It can get videos that TikTok only shows in your country.

Steps 2 and 3 are both optional. All of them must use the same bot token.

To set it up:

1. Deploy the main bot and connect Telegram to it, as described above.
2. Deploy a second copy in another region, with the same `TELEGRAM_BOT_TOKEN` and `ALLOWED_USER_IDS`. Don't run `bot.set_webhook` for this one.
3. In Render, open the **main** bot, go to **Environment**, add these settings, and save:

   | Key | Value |
   |---|---|
   | `FALLBACK_URL` | `https://your-second-bot-address.onrender.com` |
   | `COPY_NAME` | A short name, such as `US` |

   Give the second bot its own `COPY_NAME` too, such as `Frankfurt`.

4. On your Mac, start the helper with the address of the **main** bot:

   ```bash
   .venv/bin/python -m bot.mac install --helper-for https://your-bot-address.onrender.com
   ```

5. Send the bot a video that only opens in your country, then look at the Mac's log. It should say `Video sent`:

   ```bash
   tail -n 20 ~/Library/Logs/tiktok-telegram-bot.log
   ```

Each video says which one sent it, such as "Sent by: Mac mini". If the Mac is off, the main bot carries on without it. The connected Mac keeps the main bot awake, which uses most of Render's 750 free hours a month. [The guide](docs/telegram-bot.md#let-the-copies-help-each-other) has the details.

### Switch between them

Only one place can receive messages at a time, and the last one you set up takes over.

- **To your Mac:** run the `bot.mac install --allow` command.
- **To Render:** run the `bot.set_webhook` command, then `bot.mac uninstall`. Otherwise the Mac takes over again at your next login. Links still waiting for an answer are dropped, so send new ones after switching.

TikTok only shows some videos in certain countries, judged by where the bot runs. If a video fails on Render but opens for you, running the bot on your Mac, or using `tiktok-dl` there, usually works.

### Remove the bot from your Mac

This stops the bot, keeps it from starting at login, and deletes its token from your Keychain. It works the same whether the Mac was the main bot or a helper:

```bash
.venv/bin/python -m bot.mac uninstall
```

What happens next depends on what the Mac was doing:

- **It was a helper:** the bot on Render keeps working. Only videos that needed your Mac will fail.
- **It was the main bot:** nothing answers any more. To use the bot on Render instead, run the `bot.set_webhook` command.

Check that it's gone. This should say `Could not find service`:

```bash
launchctl print gui/$(id -u)/tiktok-telegram-bot
```

The log stays behind. Delete it if you don't need it:

```bash
rm ~/Library/Logs/tiktok-telegram-bot.log
```

`tiktok-dl` still works after this. To start the bot on the Mac again, run its `install` command.

If you've already deleted the project folder, remove the bot by hand with these three commands:

```bash
launchctl bootout gui/$(id -u)/tiktok-telegram-bot
```

```bash
rm ~/Library/LaunchAgents/tiktok-telegram-bot.plist
```

```bash
security delete-generic-password -a bot -s tiktok-telegram-bot
```

## Options

```
Options:
  -o, --output PATH    Output directory (default: current directory)
  -f, --filename TEXT  Custom filename without extension
  --info               Show video info without downloading
  --timeout FLOAT      Request timeout in seconds (default: 30)
  --help               Show help message
```

## Development

### Run tests

```bash
pip install -e ".[dev]"
pytest tests/
```

### Project structure

```
tiktok-video-downloader/
├── pyproject.toml          # Project configuration
├── render.yaml             # Hosting setup for the Telegram bot
├── downloader/
│   ├── cli.py              # The tiktok-dl command
│   ├── scraper.py          # Finds and downloads the video
│   └── utils.py            # Links and file names
├── bot/
│   ├── app.py              # Web app that receives Telegram's messages
│   ├── handler.py          # What the bot replies
│   ├── people.py           # Who may use the bot
│   ├── telegram.py         # Calls to Telegram
│   ├── fallback.py         # Lets one copy of the bot ask another for help
│   ├── polling.py          # Collects messages without a public address
│   ├── mac.py              # Runs the bot on a Mac
│   ├── config.py           # Settings
│   └── set_webhook.py      # Connects Telegram to the bot
├── docs/                   # Telegram bot guide and design notes
└── tests/
```

## Important Notes

### How downloads work

1. [yt-dlp](https://github.com/yt-dlp/yt-dlp) downloads the video directly from TikTok, Facebook or Instagram.
2. If that fails for a TikTok video, the link is sent to tikwm.com, a third-party service, as a backup. Facebook and Instagram links are never sent there.

These sites limit automated requests, so a download can still fail, especially after many in a short time.

Only download videos you have the right to use.

### Troubleshooting

If you see `zsh: no such file or directory: .venv/bin/tiktok-dl`, the virtual environment exists but the package has not been installed into it yet. From the repository root, run:

```bash
.venv/bin/python -m pip install -e .
```

This creates the `tiktok-dl` executable inside `.venv/bin/`.

If you see `bad interpreter` or `no such file or directory: .venv/bin/python`, the Python version the environment was made with is gone. Recreate it, then run the command above again:

```bash
python3 -m venv --clear .venv
```

If downloads fail:

1. **Check the link**: Make sure the video exists, is public, and opens in your region
2. **Wait and retry**: The site may be limiting how often you can download
3. **Update yt-dlp**: These sites change often, and yt-dlp is updated to match

```bash
.venv/bin/python -m pip install --upgrade yt-dlp
```

This updates `tiktok-dl`. If the bot runs on your Mac, run its `install` command again to restart it. On Render, raise the `yt-dlp` version in `pyproject.toml` and push.

## License

MIT
