"""Download videos from TikTok, without a watermark, and from Facebook and Instagram.

yt-dlp reads the video directly from the site. If TikTok refuses, the tikwm.com
service is used as a backup. There is no backup for the other sites.
"""

import logging
import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Callable, Optional, Tuple, Union
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
import yt_dlp

from .utils import (
    extract_video_id,
    find_video_url,
    get_output_path,
    is_photo_url,
    is_share_link,
    plain_url,
    sanitize_filename,
    site_of,
)

logger = logging.getLogger(__name__)

BACKUP_API = "https://www.tikwm.com/api/"
BACKUP_SECONDS = 20  # It often needs more than ten seconds to answer.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)
MAX_REDIRECTS = 5
# Leave the backup some time when TikTok itself is slow.
DIRECT_SHARE_OF_TIME = 0.6
DIRECT_ATTEMPTS = 3
REGION_LOCK_CODE = "status code 10231"
# Without these, a short link could lead to a whole profile or another site.
EXTRACTORS = {
    "TikTok": ["TikTok", r"vm\.tiktok"],
    "Facebook": ["facebook", "facebook:reel"],
    "Instagram": ["Instagram"],
}
# How yt-dlp's message reads when a site hides a post from visitors.
NEEDS_LOGIN = re.compile(
    r"--cookies|without being logged-in|registered users|requires authentication"
    r"|No video formats found"
)
UNPLAYABLE_CODEC = "bytevc2"  # TikTok's own format. Only its app can play it.

ProgressCallback = Callable[[int, Optional[int]], None]


class ScraperError(Exception):
    """The video could not be downloaded."""


class TimeLimitError(ScraperError):
    def __init__(self):
        super().__init__("The download took too long")


class RegionLockedError(ScraperError):
    def __init__(self):
        super().__init__("TikTok only shows this video in some countries")


class LoginNeededError(ScraperError):
    def __init__(self, site: str):
        super().__init__(f"{site} shows no public video there")
        self.site = site


class FinalError(ScraperError):
    """A problem with the post itself, so trying another method won't help."""


class InvalidLinkError(FinalError):
    pass


class PhotoPostError(FinalError):
    def __init__(self):
        super().__init__("This is a photo post, not a video")


class NoReadyVideoError(ScraperError):
    """The site only offers picture and sound separately, or only sound."""

    def __init__(self):
        super().__init__("There is no ready-made version with sound")


class VideoTooLargeError(FinalError):
    def __init__(self):
        super().__init__("The video is larger than the size limit")


@dataclass(frozen=True)
class VideoInfo:
    video_id: str
    author: str
    description: str
    video_url: str
    duration: int
    width: int
    height: int


@dataclass(frozen=True)
class DownloadedVideo:
    path: Path
    info: VideoInfo


class BadFileError(ScraperError):
    """The file isn't a video. Another version of the same video may be fine."""

    def __init__(self):
        super().__init__("The file received isn't a video")


def _check_is_video(path: Path) -> None:
    """Some TikTok servers answer with success and a 20-byte stub."""
    with open(path, "rb") as file:
        if file.read(8)[4:] != b"ftyp":  # How every MP4 file starts.
            raise BadFileError()


def mp4_details(path: Path) -> Tuple[int, int, int]:
    """Read the width, height and seconds from an MP4 file. What it can't read is 0."""

    def boxes(data):
        start = 0
        while start + 8 <= len(data):
            length = int.from_bytes(data[start : start + 4], "big")
            if length < 8:
                return
            yield data[start + 4 : start + 8], data[start + 8 : start + length]
            start += length

    def number(data, start, size=4):
        return int.from_bytes(data[start : start + size], "big")

    width = height = seconds = 0
    with open(path, "rb") as file:
        while len(header := file.read(8)) == 8:
            length = number(header, 0)
            if length == 1:  # A large box gives its length after the header.
                length = number(file.read(8), 0, 8) - 8
            if length < 8:
                break
            if header[4:] != b"moov":
                file.seek(length - 8, 1)
                continue
            for kind, content in boxes(file.read(length - 8)):
                if kind == b"mvhd" and content:
                    long = content[0] == 1  # Uses longer numbers.
                    scale = number(content, 20 if long else 12)
                    length = number(content, 24, 8) if long else number(content, 16)
                    seconds = round(length / scale) if scale else 0
                elif kind == b"trak" and not (width and height):
                    track = dict(boxes(content)).get(b"tkhd", b"")
                    width, height = (number(track[-8:], i, 2) for i in (0, 4))
            break
    return width, height, seconds


class _Deadline:
    def __init__(self, seconds: Optional[float]):
        self._ends_at = None if seconds is None else monotonic() + seconds

    def check(self) -> None:
        if self._ends_at is not None and monotonic() > self._ends_at:
            raise TimeLimitError()


class _SilentLogger:
    """yt-dlp prints errors by default. They are raised as exceptions as well."""

    def debug(self, message):
        pass

    info = warning = error = debug


def _format_picker(prefer_h264: bool, max_bytes: Optional[int], tried: Optional[set] = None):
    """Build the function yt-dlp calls to choose between a video's versions.

    Each choice is added to tried, and versions already in it are skipped.
    """
    tried = set() if tried is None else tried

    def size(fmt):
        return fmt.get("filesize") or fmt.get("filesize_approx")

    def quality(fmt):
        # yt-dlp ranks newer codecs first, even when they are compressed far harder.
        return (fmt.get("width") or 0) * (fmt.get("height") or 0), fmt.get("tbr") or 0

    def pick(context):
        videos = [
            f
            for f in context["formats"]  # Sorted from worst to best.
            if f.get("vcodec") not in ("none", UNPLAYABLE_CODEC) and f.get("acodec") != "none"
        ]
        if not videos:
            raise NoReadyVideoError()

        clean = [f for f in videos if "watermarked" not in (f.get("format_note") or "")]
        if not clean:
            raise ScraperError("Only a watermarked version is available")

        if max_bytes:
            clean = [f for f in clean if (size(f) or 0) <= max_bytes]
            if not clean:
                raise VideoTooLargeError()
        clean = [f for f in clean if f.get("format_id") not in tried]
        if not clean:
            raise BadFileError()
        if prefer_h264:
            clean = [f for f in clean if (f.get("vcodec") or "").startswith(("h264", "avc"))] or clean
        if max_bytes:
            clean = [f for f in clean if size(f)] or clean
        best = max(reversed(clean), key=quality)  # On a tie, yt-dlp's favourite.
        tried.add(best.get("format_id"))
        yield best

    return pick


class VideoScraper:
    def __init__(
        self,
        timeout: float = 30.0,
        client: Optional[httpx.Client] = None,
        ydl_class=yt_dlp.YoutubeDL,
    ):
        self.timeout = timeout
        self.client = client or httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout)
        self._ydl_class = ydl_class

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    # --- Public API ------------------------------------------------------

    def resolve_url(self, text: str) -> str:
        """Find the video link in the text and return its full form."""
        url = find_video_url(text)
        if url is None:
            raise InvalidLinkError("No TikTok, Facebook or Instagram video link found")
        if site_of(url) != "TikTok":
            return self._follow_share_link(url) if is_share_link(url) else url
        if extract_video_id(url) is None:
            url = self._follow_short_link(url)
        if is_photo_url(url):
            raise PhotoPostError()

        video_id = extract_video_id(url)
        if video_id is None:  # A short link TikTok wouldn't resolve for us.
            return url
        user = re.search(r"/@([\w.-]+)/", url)
        return f"https://www.tiktok.com/@{user.group(1) if user else '_'}/video/{video_id}"

    def get_video_info(self, url: str) -> VideoInfo:
        url = self.resolve_url(url)
        backup = None
        if site_of(url) == "TikTok":
            backup = lambda: self._backup_info(self._ask_backup(url))  # noqa: E731
        return self._first_that_works(
            lambda: self._run_ytdlp(url, {"format": _format_picker(False, None)}, download=False),
            backup,
        )

    def download(
        self,
        url: str,
        output_dir: Union[str, Path] = ".",
        filename: Optional[str] = None,
        *,
        prefer_h264: bool = False,
        max_bytes: Optional[int] = None,
        time_limit: Optional[float] = None,
        on_progress: Optional[ProgressCallback] = None,
    ) -> DownloadedVideo:
        """Download the video, returning where it was saved and its details.

        prefer_h264 trades resolution for a format that plays on more devices.
        """
        deadline = _Deadline(time_limit)
        direct_deadline = _Deadline(time_limit and time_limit * DIRECT_SHARE_OF_TIME)
        url = self.resolve_url(url)
        has_backup = site_of(url) == "TikTok"

        # Not inside output_dir, because yt-dlp gives "%" and "$" in paths a meaning.
        with TemporaryDirectory(prefix="tiktok-") as folder:
            part = Path(folder) / "video.mp4"
            info = self._first_that_works(
                lambda: self._download_direct(
                    url,
                    part,
                    prefer_h264,
                    max_bytes,
                    direct_deadline if has_backup else deadline,
                    on_progress,
                ),
                has_backup
                and (
                    lambda: self._download_backup(
                        url, part, prefer_h264, max_bytes, deadline, on_progress
                    )
                ),
                deadline,
            )
            width, height, duration = mp4_details(part)
            if not (info.width and info.height):
                info = replace(info, width=width, height=height)
            if not info.duration:
                info = replace(info, duration=duration)
            final = self._final_path(output_dir, filename, info)
            shutil.move(part, final)
        return DownloadedVideo(final, info)

    # --- Shared steps ----------------------------------------------------

    def _follow_short_link(self, short_url: str) -> str:
        url = short_url
        for _ in range(MAX_REDIRECTS):
            try:
                response = self.client.head(url, follow_redirects=False)
            except httpx.HTTPError:
                return short_url
            if response.status_code >= 400:
                return short_url
            if not response.has_redirect_location:
                break
            url = urljoin(url, response.headers["location"])
            host = urlsplit(url).hostname or ""
            if host != "tiktok.com" and not host.endswith(".tiktok.com"):
                break
            if extract_video_id(url):
                return url
        raise InvalidLinkError("This link has expired or doesn't lead to a video")

    def _follow_share_link(self, short_url: str) -> str:
        site = site_of(short_url)
        try:
            # Facebook answers 400 unless the request looks like opening a page.
            response = self.client.head(
                short_url, headers={"Sec-Fetch-Mode": "navigate"}, follow_redirects=False
            )
        except httpx.HTTPError as error:
            raise ScraperError(f"{site} didn't answer ({type(error).__name__})") from error

        target = urljoin(short_url, response.headers.get("location", ""))
        if re.match(r"/(accounts/)?login", urlsplit(target).path):  # It names the hidden post.
            target = urljoin(short_url, parse_qs(urlsplit(target).query).get("next", [""])[0])
        video = plain_url(target) if site_of(target) == site else None
        if video is None or is_share_link(video):
            raise ScraperError(f"{site} didn't say where the link leads (HTTP {response.status_code})")
        return video

    @staticmethod
    def _first_that_works(direct, backup, deadline: Optional[_Deadline] = None):
        if not backup:
            return direct()
        try:
            return direct()
        except NoReadyVideoError:
            # Usually a photo post, but TikTok offers us some videos as sound only.
            direct_error = PhotoPostError()
        except FinalError:
            raise
        except ScraperError as error:
            direct_error = error

        if deadline:
            deadline.check()
        logger.warning("Asking the backup service, because TikTok failed: %s", direct_error)
        try:
            return backup()
        except (FinalError, TimeLimitError):
            raise
        except ScraperError as backup_error:
            logger.warning("The backup service failed too: %s", backup_error)
            if isinstance(direct_error, (PhotoPostError, RegionLockedError, TimeLimitError)):
                raise direct_error from backup_error
            raise ScraperError(
                f"TikTok: {direct_error}. Backup service: {backup_error}"
            ) from backup_error

    @staticmethod
    def _final_path(output_dir, filename: Optional[str], info: VideoInfo) -> Path:
        if filename:
            return get_output_path(output_dir, filename)
        name = sanitize_filename(info.description or f"video_{info.video_id}")
        path = get_output_path(output_dir, f"{name}.mp4")
        if path.exists():  # Many videos share a title such as "#fyp".
            path = path.with_name(f"{name}_{info.video_id}.mp4")
        return path

    # --- Directly from the site ------------------------------------------

    def _run_ytdlp(self, url: str, options: dict, download: bool) -> VideoInfo:
        options = {
            "quiet": True,
            "noprogress": True,
            "logger": _SilentLogger(),
            "color": "never",
            "allowed_extractors": EXTRACTORS[site_of(url)],
            "cachedir": False,
            "noplaylist": True,
            "playlist_items": "1",  # A post can hold several videos.
            "socket_timeout": min(self.timeout, 10),
            "retries": 1,
            "extractor_retries": 1,
            **options,
        }
        try:
            with self._ydl_class(options) as ydl:
                data = ydl.extract_info(url, download=download)
        except yt_dlp.utils.YoutubeDLError as error:
            if REGION_LOCK_CODE in str(error):
                raise RegionLockedError() from error
            if "There is no video in this post" in str(error):
                raise PhotoPostError() from error
            if site_of(url) != "TikTok" and NEEDS_LOGIN.search(str(error)):
                logger.warning("%s: %s", site_of(url), error)
                raise LoginNeededError(site_of(url)) from error
            raise ScraperError(str(error).removeprefix("ERROR: ")) from error

        if data.get("_type") == "playlist":
            data = next(iter(data.get("entries") or []), None)
        if not data:
            raise ScraperError("No video found")
        return VideoInfo(
            video_id=str(data.get("id") or "unknown"),
            author=data.get("channel") or data.get("uploader") or "unknown",
            description=data.get("description") or data.get("title") or "",
            video_url=data.get("url") or "",
            duration=int(data.get("duration") or 0),
            width=data.get("width") or 0,
            height=data.get("height") or 0,
        )

    def _download_direct(self, url, path, prefer_h264, max_bytes, deadline, on_progress):
        def on_status(status):
            deadline.check()
            done = status.get("downloaded_bytes") or 0
            total = status.get("total_bytes")
            if max_bytes and max(done, total or 0) > max_bytes:
                raise VideoTooLargeError()
            if on_progress and status.get("status") == "downloading":
                on_progress(done, total)

        tried = set()
        options = {
            "format": _format_picker(prefer_h264, max_bytes, tried),
            "outtmpl": str(path),
            "progress_hooks": [on_status],
            # Never build on what an earlier attempt left behind.
            "overwrites": True,
            "continuedl": False,
            "nopart": True,
        }
        problem = None
        for attempt in range(1, DIRECT_ATTEMPTS + 1):
            deadline.check()
            try:
                info = self._run_ytdlp(url, options, download=True)
                if not path.exists():
                    raise ScraperError("No video file was received")
                _check_is_video(path)
                return info
            except (BadFileError, VideoTooLargeError) as error:
                path.unlink(missing_ok=True)
                if len(tried) < attempt:  # There was no other version to try.
                    raise problem or error
                problem = error
        raise problem

    # --- Backup service --------------------------------------------------

    def _ask_backup(self, url: str) -> dict:
        try:
            response = self.client.post(
                BACKUP_API,
                data={"url": url, "hd": 1},
                timeout=max(self.timeout, BACKUP_SECONDS),
            )
            response.raise_for_status()
            reply = response.json()
        except httpx.HTTPStatusError as error:
            raise ScraperError(f"It answered HTTP {error.response.status_code}") from error
        except (httpx.HTTPError, ValueError) as error:
            raise ScraperError(f"No usable answer ({type(error).__name__})") from error

        data = reply.get("data") if isinstance(reply, dict) else None
        if not data or reply.get("code") != 0:
            reason = reply.get("msg") if isinstance(reply, dict) else None
            raise ScraperError(reason or "Unexpected answer")
        if data.get("images"):
            raise PhotoPostError()
        return data

    @staticmethod
    def _backup_info(data: dict) -> VideoInfo:
        return VideoInfo(
            video_id=str(data.get("id") or "unknown"),
            author=(data.get("author") or {}).get("nickname") or "unknown",
            description=data.get("title") or "",
            video_url=urljoin(BACKUP_API, data.get("hdplay") or data.get("play") or ""),
            duration=int(data.get("duration") or 0),
            width=data.get("width") or 0,
            height=data.get("height") or 0,
        )

    def _download_backup(self, url, path, prefer_h264, max_bytes, deadline, on_progress):
        data = self._ask_backup(url)
        versions = [("hdplay", "hd_size"), ("play", "size")]
        if prefer_h264:  # "play" is the widely playable file.
            versions.reverse()
        files = [(data[link], data.get(size) or 0) for link, size in versions if data.get(link)]
        if not files:
            raise ScraperError("No video link in the answer")
        if max_bytes:
            files = [(link, size) for link, size in files if size <= max_bytes]
            if not files:
                raise VideoTooLargeError()

        for link, _ in files:
            try:
                self._save(urljoin(BACKUP_API, link), path, max_bytes, deadline, on_progress)
                _check_is_video(path)
                return self._backup_info(data)
            except httpx.HTTPError as error:
                problem = ScraperError(f"Download failed ({type(error).__name__})")
            except (BadFileError, VideoTooLargeError) as error:
                problem = error
        raise problem

    def _save(self, link, path, max_bytes, deadline, on_progress):
        with self.client.stream("GET", link, follow_redirects=True) as response:
            response.raise_for_status()
            if not response.headers.get("content-type", "").startswith("video/"):
                raise BadFileError()
            total = int(response.headers.get("content-length") or 0) or None
            done = 0
            with open(path, "wb") as file:
                for chunk in response.iter_bytes(64 * 1024):
                    deadline.check()
                    done += len(chunk)
                    if max_bytes and done > max_bytes:
                        raise VideoTooLargeError()
                    file.write(chunk)
                    if on_progress:
                        on_progress(done, total)
