import httpx
import pytest

from bot.fallback import Job, OtherCopy
from bot.handler import HELP, Bot, explain
from downloader.scraper import (
    InvalidLinkError,
    LoginNeededError,
    PhotoPostError,
    ScraperError,
    VideoScraper,
    VideoTooLargeError,
    mp4_details,
)
from downloader.utils import find_video_url
from tests.fakes import fake_ydl, http_client, mp4, redirect
from tests.test_bot import SETTINGS, message, server, telegram  # noqa: F401

REEL = "https://www.facebook.com/reel/1214822427776763"
SHARE = "https://www.facebook.com/share/r/1A1eFSADdP/"
WATCH = "https://www.facebook.com/watch/?v=1874616543670698"
TIKTOK = "https://www.tiktok.com/@user/video/123"
# Facebook says nothing about the codecs or sizes of its ready-made files.
SD = {"format_id": "sd"}
HD = {"format_id": "hd"}
SILENT = {"format_id": "1v", "vcodec": "vp09", "acodec": "none", "width": 1080, "height": 1920}
SOUND = {"format_id": "1a", "vcodec": "none", "acodec": "mp4a"}
FORMATS = (SOUND, SD, HD, SILENT)


def make(routes=None, **ydl):
    ydl.setdefault("formats", FORMATS)
    return VideoScraper(client=http_client(routes or {}), ydl_class=fake_ydl(**ydl))


# --- Recognising links -----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"{REEL}/?rdid=x&share_url=y", REEL),
        ("look https://web.facebook.com/reel/1214822427776763 !", REEL),
        ("facebook.com/reel/1214822427776763", REEL),
        ("https://facebook.com/watch?v=1874616543670698&ref=sharing", WATCH),
        ("https://business.facebook.com/watch/?ref=x&v=1874616543670698", WATCH),
        ("https://m.facebook.com/watch/live/?v=1874616543670698", WATCH),
        ("https://www.facebook.com/video.php?v=1874616543670698", WATCH),
        (
            "https://www.facebook.com/cnn/videos/10155529876156509/?fref=nf",
            "https://www.facebook.com/cnn/videos/10155529876156509",
        ),
        (
            "https://www.facebook.com/page/videos/a-title/123456/",
            "https://www.facebook.com/page/videos/a-title/123456",
        ),
        (
            "https://www.facebook.com/attn/posts/pfbid0j1Czf2gGDVq?x=1",
            "https://www.facebook.com/attn/posts/pfbid0j1Czf2gGDVq",
        ),
        (
            "https://www.facebook.com/groups/12345/permalink/67890/",
            "https://www.facebook.com/groups/12345/permalink/67890",
        ),
        (
            "https://m.facebook.com/story.php?story_fbid=103586&id=116132&mibextid=z",
            "https://www.facebook.com/story.php?story_fbid=103586&id=116132",
        ),
        (f"{SHARE}?mibextid=wwXIfr", "https://www.facebook.com/share/r/1A1eFSADdP"),
        ("https://www.facebook.com/share/v/abc/", "https://www.facebook.com/share/v/abc"),
        ("https://www.facebook.com/share/1abcDEF/", "https://www.facebook.com/share/1abcDEF"),
        ("https://fb.watch/Lin7SdSUX_/", "https://fb.watch/Lin7SdSUX_"),
        (TIKTOK, TIKTOK),
    ],
)
def test_finds_video_links(text, expected):
    assert find_video_url(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "https://www.facebook.com/cnn",
        "https://www.facebook.com/",
        "https://www.facebook.com/watch/",
        "https://www.facebook.com/login/?next=https%3A%2F%2Fwww.facebook.com%2Freel%2F1",
        "https://evilfacebook.com/reel/123",
        "https://facebook.com.evil.example/reel/123",
        "https://evil.example/facebook.com/reel/123",
        "https://notfb.watch/abc",
    ],
)
def test_ignores_other_facebook_pages_and_lookalikes(text):
    assert find_video_url(text) is None


def test_the_first_link_wins():
    assert find_video_url(f"{REEL} and {TIKTOK}") == REEL
    assert find_video_url(f"{TIKTOK} and {REEL}") == TIKTOK


# --- Short links -------------------------------------------------------------


def short(location):
    return make({SHARE.rstrip("/"): redirect(location)})


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        (f"{REEL}/?rdid=x", REEL),
        ("https://business.facebook.com/watch/?v=1874616543670698&ref=sharing", WATCH),
        ("https://www.facebook.com/login/?next=https%3A%2F%2Fwww.facebook.com%2Freel%2F1214822427776763%2F", REEL),
    ],
)
def test_share_link_is_followed_to_the_video(location, expected):
    assert short(location).resolve_url(SHARE) == expected


def test_share_link_never_leaves_facebook():
    # http_client fails the test if evil.example is requested.
    with pytest.raises(ScraperError):
        short("https://evil.example/reel/123").resolve_url(SHARE)


@pytest.mark.parametrize("answer", [httpx.Response(400), httpx.ConnectError("down"), httpx.Response(200)])
def test_unanswered_share_link_may_still_work_from_another_copy(answer):
    with pytest.raises(ScraperError) as failure:
        make({SHARE.rstrip("/"): answer}).resolve_url(SHARE)
    assert not isinstance(failure.value, InvalidLinkError)


def test_share_link_request_looks_like_opening_a_page():
    seen = []

    def serve(request):
        seen.append(request.headers.get("Sec-Fetch-Mode"))
        return redirect(REEL)

    client = httpx.Client(transport=httpx.MockTransport(serve))
    VideoScraper(client=client, ydl_class=fake_ydl()).resolve_url(SHARE)
    assert seen == ["navigate"]  # Facebook answers 400 without it.


# --- Downloading ---------------------------------------------------------------


def test_downloads_hd_with_sound(tmp_path):
    result = make().download(REEL, tmp_path, prefer_h264=True)
    assert result.path.read_bytes() == mp4(b"hd")


def test_uses_sd_when_hd_is_too_large(tmp_path):
    ydl = fake_ydl(formats=FORMATS, bodies={"hd": b"x" * 500, "sd": b"small"})
    scraper = VideoScraper(client=http_client({}), ydl_class=ydl)
    assert scraper.download(REEL, tmp_path, max_bytes=100).path.read_bytes() == mp4(b"small")


def test_says_when_every_version_is_too_large(tmp_path):
    ydl = fake_ydl(formats=FORMATS, bodies={"hd": b"x" * 500, "sd": b"x" * 400})
    with pytest.raises(VideoTooLargeError):
        VideoScraper(client=http_client({}), ydl_class=ydl).download(REEL, tmp_path, max_bytes=100)


def test_post_with_several_videos_gives_the_first(tmp_path):
    result = make(as_playlist=True).download(REEL, tmp_path)
    assert result.info.video_id == "123"


@pytest.mark.parametrize(
    "error",
    [
        "[facebook] 1: This video is only available for registered users. Use --cookies",
        "[facebook] 1: This video is age-restricted and requires authentication. Use --cookies",
        "[facebook] 1: No video found. Check if this post is accessible in your browser "
        "without being logged-in",
        "[facebook] 1: No video formats found!; please report this issue on",
    ],
)
def test_posts_that_need_a_login_are_recognised(tmp_path, error):
    with pytest.raises(LoginNeededError):
        make(error=error).download(REEL, tmp_path)


def test_tiktok_backup_is_never_asked_about_facebook(tmp_path):
    # http_client fails the test if tikwm.com is requested.
    with pytest.raises(ScraperError, match="timed out"):
        make(error="[facebook] 1: timed out").download(REEL, tmp_path)


def test_silent_only_video_is_not_called_a_photo_post(tmp_path):
    with pytest.raises(ScraperError) as failure:
        make(formats=(SOUND, SILENT)).download(REEL, tmp_path)
    assert not isinstance(failure.value, PhotoPostError)


def test_info(tmp_path):
    assert make().get_video_info(REEL).author == "Some Author"


# --- In the bot ------------------------------------------------------------------


def test_bot_sends_facebook_videos(telegram, server):  # noqa: F811
    Bot(SETTINGS, telegram, make).handle(message(f"look {REEL}"))
    assert len(server.sent("sendVideo")) == 1


def test_bot_explains_posts_that_need_a_login():
    reply = explain(LoginNeededError("Facebook"))
    assert "private" in reply and "group" in reply


def test_help_mentions_both_sites():
    assert "TikTok" in HELP and "Facebook" in HELP


# --- Getting help from other copies ----------------------------------------------


def test_facebook_goes_to_the_mac_without_waking_the_other_hosted_copy():
    # http_client fails the test if the other copy is contacted.
    other = OtherCopy("https://eu.example", "secret", http_client({}))
    assert other.deliver(Job(REEL, 1)) is False
    assert other.deliver(Job(SHARE, 1)) is False


def test_the_real_reason_is_logged(tmp_path, caplog):
    reason = "[facebook] 1: This video is only available for registered users."
    with pytest.raises(LoginNeededError):
        make(error=reason).download(REEL, tmp_path)
    assert reason in caplog.text


# --- Size of the picture -----------------------------------------------------------


def box(kind, content):
    return (len(content) + 8).to_bytes(4, "big") + kind + content


def track(width, height):
    return box(b"trak", box(b"tkhd", bytes(76) + (width << 16).to_bytes(4, "big") + (height << 16).to_bytes(4, "big")))


def film(*tracks, seconds=0):
    times = bytes(12) + (1).to_bytes(4, "big") + seconds.to_bytes(4, "big") + bytes(80)
    return box(b"ftyp", b"isom") + box(b"free", b"xx") + box(b"moov", box(b"mvhd", times) + b"".join(tracks))


@pytest.mark.parametrize("content", [film(track(0, 0), track(720, 1280)), film(track(720, 1280), track(0, 0))])
def test_reads_the_picture_size_from_the_file(tmp_path, content):
    path = tmp_path / "v.mp4"
    path.write_bytes(content)
    assert mp4_details(path) == (720, 1280, 0)


@pytest.mark.parametrize("content", [b"", mp4(b"hello"), film(), film(track(0, 0)), box(b"ftyp", b"isom") + b"\x00\x00\x00\x00moov"])
def test_unreadable_picture_size_is_unknown(tmp_path, content):
    path = tmp_path / "v.mp4"
    path.write_bytes(content)
    assert mp4_details(path) == (0, 0, 0)


def test_missing_picture_size_is_filled_in(tmp_path):
    ydl = fake_ydl(formats=FORMATS, size=(None, None), raw={"hd": film(track(720, 1280))})
    result = VideoScraper(client=http_client({}), ydl_class=ydl).download(REEL, tmp_path)
    assert (result.info.width, result.info.height) == (720, 1280)
