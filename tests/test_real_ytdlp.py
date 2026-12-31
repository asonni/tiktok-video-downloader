"""Runs the real yt-dlp against a local server, with only TikTok's page faked."""

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest
from yt_dlp.extractor import tiktok

from downloader.scraper import TikTokScraper, TikTokScraperError, VideoTooLargeError
from tests.fakes import H264, HEVC, STUB, http_client, mp4

URL = "https://www.tiktok.com/@user/video/123"
SHORT = "https://vm.tiktok.com/abc123/"
BACKUP_DOWN = {"https://www.tikwm.com/api/": httpx.Response(503)}


@pytest.fixture
def server():
    files, requests = {}, []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            body = files.get(self.path, b"<video src='/x.mp4'></video>")
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4" if self.path in files else "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    yield SimpleNamespace(
        files=files, requests=requests, address=f"http://127.0.0.1:{httpd.server_port}"
    )
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def post(server, monkeypatch):
    """Publish a TikTok post with the given (version, file content) pairs."""

    def publish(*versions):
        formats = []
        for version, content in versions:
            path = f"/{version['format_id']}.mp4"
            server.files[path] = content
            formats.append({**version, "ext": "mp4", "url": server.address + path})
        monkeypatch.setattr(
            tiktok.TikTokIE,
            "_real_extract",
            lambda self, url: {"id": "123", "title": "t", "channel": "Me", "formats": formats},
        )

    return publish


def make(routes=None):
    return TikTokScraper(client=http_client(routes or {}))


def test_downloads_the_chosen_version(post, tmp_path):
    post((H264, mp4(b"small")), (HEVC, mp4(b"best")))
    assert make().download(URL, tmp_path).path.read_bytes() == mp4(b"best")
    assert make().download(URL, tmp_path, prefer_h264=True).path.read_bytes() == mp4(b"small")


def test_replaces_a_stub_with_the_next_version(post, tmp_path):
    post((H264, mp4(b"good")), (HEVC, STUB))
    assert make().download(URL, tmp_path).path.read_bytes() == mp4(b"good")


def test_unknown_size_that_is_too_large_gives_way_to_a_smaller_version(post, tmp_path):
    unknown = {**H264, "format_id": "play", "filesize": None}
    small = {**HEVC, "filesize": 20}
    post((small, mp4(b"fits")), (unknown, mp4(b"x" * 500_000)))
    video = make().download(URL, tmp_path, prefer_h264=True, max_bytes=1_000)
    assert video.path.read_bytes() == mp4(b"fits")


def test_only_version_too_large_says_so(post, tmp_path):
    post(({**H264, "filesize": None}, mp4(b"x" * 500_000)))
    with pytest.raises(VideoTooLargeError):
        make().download(URL, tmp_path, max_bytes=1_000)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("folder", ["%(id)s", "100%%", "$HOME", "plain"])
def test_any_folder_name_works(post, tmp_path, folder):
    post((H264, mp4(b"video")))
    video = make().download(URL, tmp_path / folder)
    assert video.path.parent == tmp_path / folder
    assert video.path.read_bytes() == mp4(b"video")


@pytest.mark.parametrize("target", ["https://www.tiktok.com/@someone", "{server}/internal"])
def test_unresolved_short_link_cannot_lead_anywhere_but_a_video(
    server, monkeypatch, tmp_path, target
):
    target = target.format(server=server.address)
    profiles = []
    monkeypatch.setattr(
        tiktok.TikTokVMIE, "_request_webpage", lambda *a, **k: SimpleNamespace(url=target)
    )
    monkeypatch.setattr(
        tiktok.TikTokUserIE,
        "_real_extract",
        lambda self, url: profiles.append(url) or self.playlist_result([]),
    )
    scraper = make({SHORT: httpx.Response(403), **BACKUP_DOWN})
    with pytest.raises(TikTokScraperError):
        scraper.download(SHORT, tmp_path)
    assert server.requests == []
    assert profiles == []


def test_errors_have_no_colour_codes(monkeypatch, tmp_path):
    def blocked(self, url):
        raise tiktok.ExtractorError("Blocked", expected=True)

    monkeypatch.setattr(tiktok.TikTokIE, "_real_extract", blocked)
    monkeypatch.setattr(
        sys.modules["yt_dlp.YoutubeDL"], "supports_terminal_sequences", lambda stream: True
    )
    with pytest.raises(TikTokScraperError) as failure:
        make(BACKUP_DOWN).download(URL, tmp_path)
    assert "\x1b" not in str(failure.value)
    assert "ERROR" not in str(failure.value)
