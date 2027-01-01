import re
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlsplit


# Either an explicit scheme, or a bare "vm.tiktok.com/..." that isn't the tail of
# some other address such as "evil-tiktok.com" or "other.site/tiktok.com/...".
_TIKTOK_LINK = re.compile(
    r"(?:https?://|(?<![\w./@:=-]))"
    r"((?:(?:www|m)\.)?tiktok\.com/"
    r"(?:@[\w.-]*/(?:video|photo)/\d+|v/\d+\.html|t/\w+/?)"
    r"|v[mt]\.tiktok\.com/\w+/?)",
    re.ASCII | re.IGNORECASE,
)

_FACEBOOK_LINK = re.compile(
    r"(?:https?://|(?<![\w./@:=-]))"
    r"((?:(?:www|m|web|mbasic|touch|business)\.)?facebook\.com/[^\s<>\"']+"
    r"|fb\.watch/[\w-]+)",
    re.ASCII | re.IGNORECASE,
)
_FACEBOOK_SHORT = re.compile(r"/share/(?:[a-z]/)?[\w-]+", re.ASCII)
_FACEBOOK_POST = re.compile(
    r"/reel/\d+"
    r"|/[^/]+/videos/(?:[^/]+/)?\d+"
    r"|/(?:groups/[^/]+/(?:posts|permalink)|[^/]+/posts)/(?:[^/]+/)?(?:pfbid\w+|\d+)",
    re.ASCII,
)

MAX_NAME_LENGTH = 100
MAX_NAME_BYTES = 200  # File systems allow 255 bytes, and an emoji takes four.


def find_video_url(text: str) -> Optional[str]:
    """Return the first TikTok or Facebook link in the text, without tracking parameters."""
    tiktok = _TIKTOK_LINK.search(text)
    for match in _FACEBOOK_LINK.finditer(text):
        if tiktok and tiktok.start() < match.start():
            break
        url = facebook_video_url(f"https://{match.group(1)}")
        if url:
            return url
    return f"https://{tiktok.group(1)}" if tiktok else None


def facebook_video_url(url: str) -> Optional[str]:
    """Return the plain form of a Facebook link that can hold a video."""
    parts = urlsplit(url)
    if parts.hostname == "fb.watch":
        return f"https://fb.watch{parts.path.rstrip('/')}"

    found = _FACEBOOK_SHORT.match(parts.path) or _FACEBOOK_POST.match(parts.path)
    if found:
        return f"https://www.facebook.com{found.group(0)}"

    query = {name: values[0] for name, values in parse_qs(parts.query).items()}
    page = parts.path.strip("/")
    if page in ("watch", "watch/live", "video.php") and query.get("v", "").isdecimal():
        return f"https://www.facebook.com/watch/?v={query['v']}"
    if page in ("story.php", "permalink.php") and {"story_fbid", "id"} <= query.keys():
        if re.fullmatch(r"\w+", query["story_fbid"] + query["id"], re.ASCII):
            return (
                f"https://www.facebook.com/{page}"
                f"?story_fbid={query['story_fbid']}&id={query['id']}"
            )
    return None


def is_facebook_url(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    return host in ("facebook.com", "fb.watch") or host.endswith(".facebook.com")


def is_facebook_short_link(url: str) -> bool:
    parts = urlsplit(url)
    return parts.hostname == "fb.watch" or _FACEBOOK_SHORT.match(parts.path) is not None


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
