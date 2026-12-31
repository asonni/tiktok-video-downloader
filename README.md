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

[docs/telegram-bot.md](docs/telegram-bot.md) explains how to create the bot and run it, either on your Mac or online with Render.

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

## License

MIT
