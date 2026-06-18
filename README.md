# TikTok Video Downloader

A Python CLI tool to download TikTok videos without watermark using direct scraping.

## Features

- Download TikTok videos without watermark
- Support for multiple URL formats (full URLs, short links)
- Progress bar during download
- Video metadata extraction (author, description, duration, resolution)
- Custom output directory and filename options

## Installation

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

# Install the package
pip install -e .
```

### Linux / Windows

```bash
# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install the package
pip install -e .
```

## Usage

### Basic usage
```bash
tiktok-dl "https://www.tiktok.com/@username/video/1234567890"
```

### Without activating virtual environment
If you prefer not to activate the virtual environment, you can run the tool directly:
```bash
# Using the executable directly
.venv/bin/tiktok-dl "https://www.tiktok.com/@username/video/1234567890"

# Or using Python module
python -m downloader.cli "https://www.tiktok.com/@username/video/1234567890"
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
pytest tests/
```

### Project structure
```
tiktok-video-downloader/
├── pyproject.toml          # Project configuration
├── setup.py                # Setup script
├── downloader/
│   ├── __init__.py
│   ├── cli.py              # CLI interface
│   ├── scraper.py          # TikTok scraping logic
│   └── utils.py            # Helper functions
└── tests/
    └── test_scraper.py     # Unit tests
```

## Important Notes

### TikTok Anti-Bot Measures

TikTok employs aggressive anti-bot measures including:
- Web Application Firewall (WAF)
- Rate limiting
- JavaScript challenges
- IP blocking

This tool uses realistic browser headers and attempts multiple extraction methods:
1. TikTok's internal API endpoint
2. Page scraping with embedded JSON data extraction

However, TikTok may still block requests, especially:
- High-frequency requests from the same IP
- Requests without proper cookies/session
- Requests from datacenter IPs

### Troubleshooting

If you encounter "Could not extract video data from page" errors:

1. **Wait and retry**: TikTok may be rate-limiting your IP
2. **Use a residential IP**: Datacenter IPs are more likely to be blocked
3. **Add cookies**: You may need to provide TikTok session cookies
4. **Check the URL**: Ensure the video exists and is public

### Future Improvements

To improve reliability, consider:
- Adding cookie support for authenticated requests
- Implementing request rotation and delays
- Using a headless browser (Playwright/Selenium) for JavaScript challenges
- Integrating with third-party APIs as fallback

## License

MIT
