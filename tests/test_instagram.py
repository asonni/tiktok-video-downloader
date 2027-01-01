import httpx
import pytest

from bot.fallback import Job, OtherCopy
from bot.handler import HELP, Bot, explain
from downloader.scraper import (
    LoginNeededError,
    PhotoPostError,
    ScraperError,
    VideoScraper,
    mp4_details,
)
from downloader.utils import find_video_url
from tests.fakes import fake_ydl, http_client, redirect
from tests.test_bot import SETTINGS, message, server, telegram  # noqa: F401
from tests.test_facebook import box, film, track

REEL = "https://www.instagram.com/reel/DgVOxoLIBdi"
SHARE = "https://www.instagram.com/share/BAYvKIQCfP"
# Instagram says nothing about its ready-made files.
FORMATS = ({"format_id": "1"}, {"format_id": "2"}, {"format_id": "3"})


def make(routes=None, **ydl):
    ydl.setdefault("formats", FORMATS)
    return VideoScraper(client=http_client(routes or {}), ydl_class=fake_ydl(**ydl))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"{REEL}/?igsh=abc%3D%3D", REEL),
        ("look https://instagram.com/reels/DgVOxoLIBdi/ !", REEL),
        ("instagram.com/reel/DgVOxoLIBdi", REEL),
        ("https://www.instagram.com/some.user_1/reel/DgVOxoLIBdi/", REEL),
        ("https://www.instagram.com/p/Dgc3KsOiEfs/?img_index=1", "https://www.instagram.com/p/Dgc3KsOiEfs"),
        ("https://www.instagram.com/tv/Dgc3KsOi-_s/", "https://www.instagram.com/tv/Dgc3KsOi-_s"),
        (f"{SHARE}/?x=1", SHARE),
        ("https://www.instagram.com/share/reel/BAYvKIQCfP", "https://www.instagram.com/share/reel/BAYvKIQCfP"),
    ],
)
def test_finds_instagram_links(text, expected):
    assert find_video_url(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "https://www.instagram.com/nasa/",
        "https://www.instagram.com/stories/nasa/123/",
        "https://www.instagram.com/reels/audio/123456/",
        "https://www.instagram.com/explore/tags/cats/",
        "https://evilinstagram.com/reel/DgVOxoLIBdi",
        "https://instagram.com.evil.example/reel/DgVOxoLIBdi",
    ],
)
def test_ignores_other_instagram_pages_and_lookalikes(text):
    assert find_video_url(text) is None


def test_the_first_link_wins_across_all_sites():
    tiktok, facebook = "https://vm.tiktok.com/abc123", "https://fb.watch/abc"
    assert find_video_url(f"{REEL} {facebook} {tiktok}") == REEL
    assert find_video_url(f"{facebook} {tiktok} {REEL}") == facebook
    assert find_video_url(f"{tiktok} {REEL} {facebook}") == tiktok


@pytest.mark.parametrize(
    "location",
    [f"{REEL}/?knvt=abc", "/reel/DgVOxoLIBdi/", "https://www.instagram.com/accounts/login/?next=%2Freel%2FDgVOxoLIBdi%2F"],
)
def test_share_link_is_followed(location):
    assert make({SHARE: redirect(location)}).resolve_url(SHARE) == REEL


def test_share_link_never_leaves_instagram():
    with pytest.raises(ScraperError):
        make({SHARE: redirect("https://evil.example/reel/DgVOxoLIBdi")}).resolve_url(SHARE)
    with pytest.raises(ScraperError):
        make({SHARE: redirect("https://www.facebook.com/reel/123")}).resolve_url(SHARE)


def test_downloads_the_best_ready_made_version(tmp_path):
    assert make().download(REEL, tmp_path).path.read_bytes().endswith(b"3")


@pytest.mark.parametrize(
    "error",
    [
        "[Instagram] x: This content is only available for registered users who follow this account. Use --cookies",
        "[Instagram] x: You have exceeded the rate-limit for accessing posts anonymously. Use --cookies",
        "[Instagram] x: Instagram sent an empty media response. Check if this post is accessible "
        "in your browser without being logged-in",
    ],
)
def test_posts_that_need_a_login_name_the_site(tmp_path, error):
    with pytest.raises(LoginNeededError) as failure:
        make(error=error).download(REEL, tmp_path)
    assert "Instagram" in explain(failure.value)
    assert "Facebook" not in explain(failure.value)


def test_photo_posts_are_reported_as_photos(tmp_path):
    with pytest.raises(PhotoPostError):
        make(error="[Instagram] x: There is no video in this post").download(REEL, tmp_path)


def test_goes_to_the_mac_without_waking_the_other_hosted_copy():
    assert OtherCopy("https://eu.example", "secret", http_client({})).deliver(Job(REEL, 1)) is False


def test_duration_is_read_from_the_file(tmp_path):
    header = bytes(12) + (1000).to_bytes(4, "big") + (12_600).to_bytes(4, "big") + bytes(80)
    content = box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", header) + track(720, 1280))
    path = tmp_path / "v.mp4"
    path.write_bytes(content)
    assert mp4_details(path) == (720, 1280, 13)


def test_missing_details_are_filled_in(tmp_path):
    ydl = {"size": (None, None), "duration": None, "raw": {"3": film(track(720, 1280), seconds=9)}}
    info = make(**ydl).download(REEL, tmp_path).info
    assert (info.width, info.height, info.duration) == (720, 1280, 9)


def test_bot_sends_instagram_videos(telegram, server):  # noqa: F811
    Bot(SETTINGS, telegram, make).handle(message(f"look {REEL}"))
    assert len(server.sent("sendVideo")) == 1
    assert "Instagram" in HELP


@pytest.mark.parametrize("answer", [httpx.Response(429), httpx.ConnectError("down")])
def test_unanswered_share_link_may_still_work_from_the_mac(answer):
    with pytest.raises(ScraperError, match="Instagram"):
        make({SHARE: answer}).resolve_url(SHARE)
