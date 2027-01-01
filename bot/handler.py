import logging
from collections import OrderedDict
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from typing import Callable, Sequence

from downloader.scraper import (
    FinalError,
    InvalidLinkError,
    LoginNeededError,
    PhotoPostError,
    RegionLockedError,
    VideoScraper,
    ScraperError,
    TimeLimitError,
    VideoInfo,
    VideoTooLargeError,
)
from downloader.utils import find_video_url

from .config import Settings
from .fallback import Job
from .people import People
from .telegram import TelegramClient, TelegramError, TelegramTimeout

logger = logging.getLogger(__name__)

MAX_VIDEO_BYTES = 49_000_000  # Telegram's limit is 50 MB, including the rest of the request.
DOWNLOAD_SECONDS = 40  # Telegram repeats a message that isn't answered in about a minute.
HELPER_DOWNLOAD_SECONDS = 120  # It isn't waiting for a helping copy.
CAPTION_UNITS = 1024  # Telegram counts UTF-16 units, so an emoji is two.
REMEMBERED_UPDATES = 1000

HELP = (
    "Send me a TikTok, Facebook or Instagram video link and I'll reply with the video. "
    "TikTok videos come without the watermark.\n\n"
    "In the app, tap Share, then Copy link, and paste it here."
)
OWNER_HELP = (
    "\n\nYou can also manage who uses this bot:\n"
    "/people shows everyone\n/add gives someone access\n/remove takes it away"
)
PRIVATE = "This is a private bot. To get access, send its owner your Telegram ID: {user_id}"
FAILED = (
    "I couldn't download that video. It may be private, deleted, or blocked in my region. "
    "If it looks fine to you, try again in a minute."
)
UNSENT = "I got the video but couldn't send it to you. Please try again."
UNCONFIRMED = "Telegram is slow to confirm your video. It may still arrive, so give it a minute."
UNEXPECTED = "Something went wrong on my side. Please try again."


def explain(error: ScraperError) -> str:
    if isinstance(error, InvalidLinkError):
        return "That link has expired or doesn't lead to a video. Try copying it again."
    if isinstance(error, PhotoPostError):
        return "That's a photo post. I can only download videos."
    if isinstance(error, VideoTooLargeError):
        return "That video is over the 50 MB Telegram allows bots to send."
    if isinstance(error, LoginNeededError):
        return (
            f"{error.site} doesn't show me a video there. The post may be private, from a "
            "group, age-restricted, or have no video."
        )
    if isinstance(error, RegionLockedError):
        return "TikTok only shows that video in some countries, and I'm not running in one of them."
    if isinstance(error, TimeLimitError):
        return "That took too long. Please try again in a moment."
    return FAILED


def make_caption(info: VideoInfo, sent_by: str = "") -> str:
    caption = f"{info.author}\n{info.description}".strip()
    note = f"\n\nSent by: {sent_by}" if sent_by else ""
    room = CAPTION_UNITS * 2 - len(note.encode("utf-16-le"))
    return caption.encode("utf-16-le")[:room].decode("utf-16-le", "ignore") + note


class Bot:
    def __init__(
        self,
        settings: Settings,
        telegram: TelegramClient,
        make_scraper: Callable[[], VideoScraper] = lambda: VideoScraper(timeout=10),
        helpers: Sequence = (),
    ):
        self._settings = settings
        self._people = People(settings, telegram)
        self._telegram = telegram
        self._make_scraper = make_scraper
        self._helpers = helpers  # Asked in this order when a download fails.
        self._seen = OrderedDict()
        self._seen_lock = Lock()

    def handle(self, update: dict) -> None:
        """Answer one Telegram update. Never raises, or Telegram would resend it."""
        message = update.get("message") or {}
        user_id = (message.get("from") or {}).get("id")
        chat = message.get("chat") or {}
        if not user_id or chat.get("type") != "private" or self._is_repeat(update.get("update_id")):
            return

        chat_id, message_id = chat["id"], message.get("message_id")
        try:
            reply = self._answer(user_id, chat_id, message_id, message)
        except Exception:
            logger.exception("Unexpected error")
            reply = UNEXPECTED
        if reply:
            try:
                self._telegram.send_message(chat_id, reply, message_id)
            except TelegramError as error:
                logger.error("Reply not sent: %s", error)

    def _answer(self, user_id, chat_id, message_id, message):
        """Do what was asked. Returns the text to reply with, if any."""
        is_owner = self._people.is_owner(user_id)
        if "pinned_message" in message:  # A notice that something was pinned.
            return self._people.message_was_pinned(message["pinned_message"]) if is_owner else None
        if not self._people.may_use_bot(user_id):
            return PRIVATE.format(user_id=user_id)

        text = message.get("text") or message.get("caption") or ""
        reply = self._people.command(text) if is_owner else None
        if reply:
            return reply
        url = find_video_url(text)
        if url is None:
            return HELP + OWNER_HELP if is_owner else HELP

        job = Job(url, chat_id, message_id)
        with self._uploading(chat_id):
            try:
                self._deliver(job, DOWNLOAD_SECONDS)
            except TelegramTimeout as error:
                logger.warning("Video not confirmed: %s", error)
                return UNCONFIRMED
            except TelegramError as error:
                logger.error("Video not sent: %s", error)
                return UNSENT
            except ScraperError as error:
                logger.warning("Download failed: %s", error)
                if isinstance(error, FinalError) or not self._ask_helpers(job):
                    return explain(error)
        return None

    def try_to_deliver(self, job: Job) -> bool:
        """Send a video for another copy of the bot, which deals with any failure."""
        try:
            self._deliver(job, HELPER_DOWNLOAD_SECONDS)
        except TelegramTimeout as error:
            logger.warning("Video not confirmed: %s", error)  # It probably arrives.
        except (ScraperError, TelegramError) as error:
            logger.warning("Couldn't help: %s", error)
            return False
        except Exception:
            logger.exception("Unexpected error")
            return False
        return True

    def _deliver(self, job: Job, time_limit: float) -> None:
        with TemporaryDirectory() as folder:
            with self._make_scraper() as scraper:
                video = scraper.download(
                    job.url,
                    folder,
                    prefer_h264=True,
                    max_bytes=MAX_VIDEO_BYTES,
                    time_limit=time_limit,
                )
            caption = make_caption(video.info, self._settings.copy_name)
            self._telegram.send_video(
                job.chat_id, video.path, video.info, caption, job.message_id
            )
        logger.info("Video sent: %s", video.info.video_id)

    def _ask_helpers(self, job: Job) -> bool:
        for helper in self._helpers:
            try:
                if helper.deliver(job):
                    logger.info("Another copy sent the video")
                    return True
            except Exception:
                logger.exception("Unexpected error while asking for help")
        return False

    def _is_repeat(self, update_id) -> bool:
        with self._seen_lock:
            if update_id in self._seen:
                return True
            self._seen[update_id] = True
            if len(self._seen) > REMEMBERED_UPDATES:
                self._seen.popitem(last=False)
            return False

    @contextmanager
    def _uploading(self, chat_id):
        """Keep the "sending a video..." status visible until the work is done."""
        done = Event()

        def show():
            while True:
                try:
                    self._telegram.send_uploading(chat_id)
                except TelegramError:
                    pass  # Only cosmetic.
                if done.wait(4):
                    return

        thread = Thread(target=show, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join(timeout=5)
