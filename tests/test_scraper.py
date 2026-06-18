from downloader.utils import is_valid_tiktok_url, extract_video_id, sanitize_filename


def test_valid_tiktok_urls():
    assert is_valid_tiktok_url("https://www.tiktok.com/@user/video/1234567890")
    assert is_valid_tiktok_url("https://vm.tiktok.com/abc123/")
    assert is_valid_tiktok_url("https://vt.tiktok.com/xyz789")
    assert is_valid_tiktok_url("https://www.tiktok.com/t/abc123")
    assert not is_valid_tiktok_url("https://youtube.com/watch?v=123")
    assert not is_valid_tiktok_url("not a url")


def test_extract_video_id():
    assert extract_video_id("https://www.tiktok.com/@user/video/1234567890") == "1234567890"
    assert extract_video_id("https://vm.tiktok.com/abc123/") is None


def test_sanitize_filename():
    assert sanitize_filename("Hello World!") == "Hello_World!"
    assert sanitize_filename("test<>:\"/\\|?*file") == "testfile"
    assert sanitize_filename("   spaces   ") == "spaces"
    assert sanitize_filename("") == "tiktok_video"
    assert len(sanitize_filename("a" * 200)) == 100
