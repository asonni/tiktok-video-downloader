"""Stand-ins for the network: a fake yt-dlp and a scripted HTTP server."""

from pathlib import Path

import httpx
import yt_dlp

MP4_HEADER = b"\x00\x00\x00\x18ftypisom"
STUB = b"\x00" * 20  # What TikTok's servers sometimes send instead of the video.


def mp4(content):
    return MP4_HEADER + content


H264 = {"format_id": "h264_540p", "vcodec": "h264", "acodec": "aac", "filesize": 3_000}
HEVC = {"format_id": "bytevc1_1080p", "vcodec": "h265", "acodec": "aac", "filesize": 9_000}
WATERMARKED = {
    "format_id": "download",
    "vcodec": "h264",
    "acodec": "aac",
    "format_note": "watermarked",
}
AUDIO = {"format_id": "audio", "vcodec": "none", "acodec": "mp3"}


def fake_ydl(formats=(H264, HEVC), error=None, on_download=None, body=None, stubs=(),
             bodies=None, as_playlist=False, size=(576, 1024), raw=None, duration=10):
    """Build a class that behaves like yt_dlp.YoutubeDL for one video.

    Versions whose format_id is in stubs download as a useless 20-byte file.
    """

    class FakeYoutubeDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def extract_info(self, url, download=True):
            if error:
                raise yt_dlp.utils.DownloadError(error)
            chosen = next(iter(self.options["format"]({"formats": list(formats)})))
            info = {
                "id": "123",
                "channel": "Some Author",
                "description": "A title",
                "duration": duration,
                "width": size[0],
                "height": size[1],
                "url": "https://cdn.example/video.mp4",
                "format_id": chosen["format_id"],
            }
            if download:
                if on_download:
                    on_download()
                data = STUB if chosen["format_id"] in stubs else mp4(
                    (bodies or {}).get(chosen["format_id"]) or body or chosen["format_id"].encode()
                )
                data = (raw or {}).get(chosen["format_id"], data)
                for hook in self.options["progress_hooks"]:
                    hook({
                        "status": "downloading",
                        "downloaded_bytes": len(data),
                        "total_bytes": chosen.get("filesize"),
                    })
                Path(self.options["outtmpl"]).write_bytes(data)
            return {"_type": "playlist", "id": "post", "entries": [info]} if as_playlist else info

    return FakeYoutubeDL


BLOCKED = "Your IP address is blocked from accessing this post"


def tikwm_reply(**overrides):
    data = {
        "id": "123",
        "title": "A title",
        "duration": 10,
        "size": 3_000,
        "hd_size": 9_000,
        "play": "https://cdn.example/play.mp4",
        "hdplay": "https://cdn.example/hdplay.mp4",
        "author": {"nickname": "Some Author"},
    }
    data.update(overrides)
    return {"code": 0, "msg": "success", "data": data}


def http_client(routes):
    """An httpx client answering from {url: response or exception}."""

    def handler(request):
        answer = routes.get(str(request.url).split("?")[0])
        if answer is None:
            raise AssertionError(f"Unexpected request to {request.url}")
        if isinstance(answer, Exception):
            raise answer
        return answer

    return httpx.Client(transport=httpx.MockTransport(handler))


def video_response(content):
    return httpx.Response(200, content=mp4(content), headers={"content-type": "video/mp4"})


def stub_response():
    return httpx.Response(200, content=STUB, headers={"content-type": "video/mp4"})


def redirect(location):
    return httpx.Response(302, headers={"location": location})
