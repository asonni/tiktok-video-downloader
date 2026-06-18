import re
from pathlib import Path
from typing import Optional


TIKTOK_URL_PATTERNS = [
    r"https?://(?:www\.)?tiktok\.com/@[\w.-]+/video/(\d+)",
    r"https?://(?:vm|vt)\.tiktok\.com/[\w]+/?",
    r"https?://(?:www\.)?tiktok\.com/t/[\w]+/?",
]


def is_valid_tiktok_url(url: str) -> bool:
    return any(re.match(pattern, url) for pattern in TIKTOK_URL_PATTERNS)


def extract_video_id(url: str) -> Optional[str]:
    match = re.match(TIKTOK_URL_PATTERNS[0], url)
    if match:
        return match.group(1)
    return None


def sanitize_filename(name: str, max_length: int = 100) -> str:
    name = re.sub(r'[<>:"/\\|?*\n\r]', "", name)
    name = re.sub(r"\s+", "_", name.strip())
    return name[:max_length] if name else "tiktok_video"


def get_output_path(output_dir, filename: str) -> Path:
    path = Path(output_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path / filename
