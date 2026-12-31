# TikTok Video Downloader

Download TikTok videos without the watermark, from the command line or through your own private Telegram bot.

## Features

- Download TikTok videos without watermark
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

- `https://www.tiktok.com/@username/video/1234567890`
- `https://vm.tiktok.com/abc123/`
- `https://vt.tiktok.com/xyz789`
- `https://www.tiktok.com/t/abc123`
- `https://m.tiktok.com/v/1234567890.html`

Photo posts and private videos can't be downloaded.

## Telegram bot

Send the bot a TikTok link and it replies with the video. Only the Telegram users you list can use it.

[docs/telegram-bot.md](docs/telegram-bot.md) explains how to create the bot and run it, either on your Mac or online with Render. These are the commands you'll need, run from the project folder. The ones that need the bot token ask for it and keep it hidden while you type.

### Run the bot on your Mac

Start it now and at every login. Replace `123456789` with your Telegram ID, or use `0` if you don't know it: the bot then replies to any message with your ID.

```bash
.venv/bin/python -m bot.mac install --allow 123456789
```

To allow several people, separate their IDs with commas: `--allow 123456789,987654321`.

See what it has been doing, including every video it sent:

```bash
tail -n 20 ~/Library/Logs/tiktok-telegram-bot.log
```

Stop the bot and remove it from the Mac, including its token:

```bash
.venv/bin/python -m bot.mac uninstall
```

### Run the bot on Render

Once the bot is deployed, check that it's running. It should answer `{"status":"ok"}`:

```bash
curl https://your-bot-address.onrender.com/
```

Connect Telegram to it. Use the exact address Render shows, because a similar one may belong to someone else:

```bash
.venv/bin/python -m bot.set_webhook https://your-bot-address.onrender.com
```

### Let them work together

The hosted bot can pass videos it can't get to your Mac, which sends them for it. Use the address of the bot on Render:

```bash
.venv/bin/python -m bot.mac install --helper-for https://your-bot-address.onrender.com
```

It can also ask a second hosted copy first. [The guide](docs/telegram-bot.md#let-the-copies-help-each-other) explains how, and what it uses of Render's free hours.

### Switch between them

Only one place can receive messages at a time, and the last one you set up takes over.

- **To your Mac:** run the `bot.mac install --allow` command.
- **To Render:** run the `bot.set_webhook` command, then `bot.mac uninstall`. Otherwise the Mac takes over again at your next login. Links still waiting for an answer are dropped, so send new ones after switching.

TikTok only shows some videos in certain countries, judged by where the bot runs. If a video fails on Render but opens for you, running the bot on your Mac, or using `tiktok-dl` there, usually works.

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
│   ├── handler.py          # Who may use the bot and what it replies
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

1. [yt-dlp](https://github.com/yt-dlp/yt-dlp) downloads the video directly from TikTok.
2. If that fails, the link is sent to tikwm.com, a third-party service, as a backup.

TikTok limits automated requests, so a download can still fail, especially after many in a short time.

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
2. **Wait and retry**: TikTok may be limiting how often you can download
3. **Update yt-dlp**: TikTok changes often, and yt-dlp is updated to match

```bash
.venv/bin/python -m pip install --upgrade yt-dlp
```

This updates `tiktok-dl`. If the bot runs on your Mac, run its `install` command again to restart it. On Render, raise the `yt-dlp` version in `pyproject.toml` and push.

## License

MIT
