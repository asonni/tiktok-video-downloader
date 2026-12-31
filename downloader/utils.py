import re
from pathlib import Path
from typing import Optional


# Either an explicit scheme, or a bare "vm.tiktok.com/..." that isn't the tail of
# some other address such as "evil-tiktok.com" or "other.site/tiktok.com/...".
_TIKTOK_LINK = re.compile(
    r"(?:https?://|(?<![\w./@:=-]))"
    r"((?:(?:www|m)\.)?tiktok\.com/"
    r"(?:@[\w.-]*/(?:video|photo)/\d+|v/\d+\.html|t/\w+/?)"
    r"|v[mt]\.tiktok\.com/\w+/?)",
    re.ASCII | re.IGNORECASE,
)

MAX_NAME_LENGTH = 100
MAX_NAME_BYTES = 200  # File systems allow 255 bytes, and an emoji takes four.


def find_tiktok_url(text: str) -> Optional[str]:
    """Return the first TikTok post link in the text, without tracking parameters."""
    match = _TIKTOK_LINK.search(text)
    return f"https://{match.group(1)}" if match else None


def extract_video_id(url: str) -> Optional[str]:
    match = re.search(r"/(?:video|photo|v)/(\d+)", url)
    return match.group(1) if match else None


def is_photo_url(url: str) -> bool:
    return re.search(r"/photo/\d+", url) is not None


def sanitize_filename(name: str) -> str:
    name = re.sub(r"\s+", "_", name.strip())
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "", name).lstrip(".")
    name = name[:MAX_NAME_LENGTH]
    name = name.encode()[:MAX_NAME_BYTES].decode(errors="ignore")
    return name or "tiktok_video"


def get_output_path(output_dir, filename: str) -> Path:
    path = Path(output_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path / filename
