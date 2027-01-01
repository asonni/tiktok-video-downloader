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
_INSTAGRAM_LINK = re.compile(
    r"(?:https?://|(?<![\w./@:=-]))((?:www\.)?instagram\.com/[^\s<>\"']+)",
    re.ASCII | re.IGNORECASE,
)
_SITES = {
    "TikTok": ("tiktok.com",),
    "Facebook": ("facebook.com", "fb.watch"),
    "Instagram": ("instagram.com",),
}
_SHARE_PATH = re.compile(r"/share/(?:(?:[a-z]|reel|tv)/)?[\w-]+", re.ASCII)
_INSTAGRAM_POST = re.compile(r"/(?:[\w.]+/)?(reels?|p|tv)/(?!audio/)([\w-]+)", re.ASCII)
_FACEBOOK_POST = re.compile(
    r"/reel/\d+"
    r"|/[^/]+/videos/(?:[^/]+/)?\d+"
    r"|/(?:groups/[^/]+/(?:posts|permalink)|[^/]+/posts)/(?:[^/]+/)?(?:pfbid\w+|\d+)",
    re.ASCII,
)

MAX_NAME_LENGTH = 100
MAX_NAME_BYTES = 200  # File systems allow 255 bytes, and an emoji takes four.


def find_video_url(text: str) -> Optional[str]:
    """Return the first link to a post that can hold a video, without tracking parameters."""
    found = []
    for pattern in (_TIKTOK_LINK, _FACEBOOK_LINK, _INSTAGRAM_LINK):
        found += [(match.start(), match.group(1)) for match in pattern.finditer(text)]
    for _, link in sorted(found):
        url = plain_url(f"https://{link}")
        if url:
            return url
    return None


def site_of(url: str) -> Optional[str]:
    host = (urlsplit(url).hostname or "").lower()
    for site, domains in _SITES.items():
        if any(host == domain or host.endswith(f".{domain}") for domain in domains):
            return site
    return None


def plain_url(url: str) -> Optional[str]:
    """Return the link's plain form, or None if it can't lead to a video."""
    site = site_of(url)
    if site == "Facebook":
        return _plain_facebook_url(url)
    if site == "Instagram":
        return _plain_instagram_url(url)
    return url if site else None


def is_share_link(url: str) -> bool:
    """Whether the link from an app only redirects to the real one."""
    parts = urlsplit(url)
    return parts.hostname == "fb.watch" or _SHARE_PATH.match(parts.path) is not None


def _plain_facebook_url(url: str) -> Optional[str]:
    parts = urlsplit(url)
    if parts.hostname == "fb.watch":
        return f"https://fb.watch{parts.path.rstrip('/')}"

    found = _SHARE_PATH.match(parts.path) or _FACEBOOK_POST.match(parts.path)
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


def _plain_instagram_url(url: str) -> Optional[str]:
    path = urlsplit(url).path
    share = _SHARE_PATH.match(path)
    if share:
        return f"https://www.instagram.com{share.group(0)}"
    post = _INSTAGRAM_POST.match(path)
    if post:
        kind = "reel" if post.group(1) == "reels" else post.group(1)
        return f"https://www.instagram.com/{kind}/{post.group(2)}"
    return None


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
