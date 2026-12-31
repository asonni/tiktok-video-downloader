import pytest

from downloader.utils import (
    extract_video_id,
    find_tiktok_url,
    is_photo_url,
    sanitize_filename,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.tiktok.com/@user/video/1234567890",
        "https://tiktok.com/@user.name-1/video/1234567890",
        "https://m.tiktok.com/v/1234567890.html",
        "https://www.tiktok.com/@user/photo/1234567890",
        "https://vm.tiktok.com/abc123/",
        "https://vt.tiktok.com/xyz789",
        "https://www.tiktok.com/t/abc123",
    ],
)
def test_finds_every_supported_link_form(url):
    assert find_tiktok_url(url) == url


def test_finds_link_inside_surrounding_text():
    text = "شاهد هذا 😂 https://vm.tiktok.com/abc123/ it's great"
    assert find_tiktok_url(text) == "https://vm.tiktok.com/abc123/"


def test_drops_tracking_parameters():
    url = "https://www.tiktok.com/@user/video/123?is_from_webapp=1&sender_device=pc"
    assert find_tiktok_url(url) == "https://www.tiktok.com/@user/video/123"


def test_accepts_link_typed_without_https():
    assert find_tiktok_url("vm.tiktok.com/abc123") == "https://vm.tiktok.com/abc123"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not a url",
        "https://youtube.com/watch?v=123",
        "https://www.tiktok.com/@user",
        "https://evil-tiktok.com/@user/video/123",
        "https://tiktok.com.evil.example/@user/video/123",
        "https://evil.example/www.tiktok.com/@user/video/123",
        "https://evil.example/?next=https:vm.tiktok.com/abc123",
    ],
)
def test_ignores_everything_else(text):
    assert find_tiktok_url(text) is None


def test_extract_video_id():
    assert extract_video_id("https://www.tiktok.com/@user/video/123?x=1") == "123"
    assert extract_video_id("https://www.tiktok.com/@user/photo/456") == "456"
    assert extract_video_id("https://m.tiktok.com/v/789.html") == "789"
    assert extract_video_id("https://vm.tiktok.com/abc123/") is None


def test_is_photo_url():
    assert is_photo_url("https://www.tiktok.com/@user/photo/456")
    assert not is_photo_url("https://www.tiktok.com/@user/video/456")


def test_sanitize_filename():
    assert sanitize_filename("Hello World!") == "Hello_World!"
    assert sanitize_filename("test<>:\"/\\|?*file") == "testfile"
    assert sanitize_filename("   spaces   ") == "spaces"
    assert sanitize_filename("") == "tiktok_video"
    assert len(sanitize_filename("a" * 200)) == 100


def test_sanitize_filename_never_makes_hidden_or_empty_names():
    assert sanitize_filename("...secret") == "secret"
    assert sanitize_filename("???") == "tiktok_video"


def test_sanitize_filename_fits_the_filesystem_limit_for_emoji_titles():
    name = sanitize_filename("😂" * 200)
    assert len(name.encode()) <= 200
    assert set(name) == {"😂"}
