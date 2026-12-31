import httpx
import pytest

from downloader import scraper as scraper_module
from downloader.scraper import (
    InvalidLinkError,
    PhotoPostError,
    RegionLockedError,
    TikTokScraper,
    TikTokScraperError,
    TimeLimitError,
    VideoTooLargeError,
)
from tests.fakes import (
    AUDIO,
    BLOCKED,
    H264,
    HEVC,
    WATERMARKED,
    fake_ydl,
    http_client,
    mp4,
    redirect,
    stub_response,
    tikwm_reply,
    video_response,
)

URL = "https://www.tiktok.com/@user/video/123"
SHORT = "https://vm.tiktok.com/abc123/"
TIKWM = "https://www.tikwm.com/api/"


def make(ydl=None, routes=None):
    return TikTokScraper(client=http_client(routes or {}), ydl_class=ydl or fake_ydl())


def tikwm_only(reply, **files):
    routes = {TIKWM: httpx.Response(200, json=reply)}
    routes.update({f"https://cdn.example/{k}.mp4": v for k, v in files.items()})
    return make(fake_ydl(error=BLOCKED), routes)


# --- Links ---------------------------------------------------------------


def test_full_link_needs_no_network():
    assert make().resolve_url(f"look {URL}?x=1") == URL


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        ("https://tiktok.com/@user/video/123", URL),
        ("https://m.tiktok.com/v/123.html", "https://www.tiktok.com/@_/video/123"),
    ],
)
def test_other_link_forms_become_the_standard_one(link, expected):
    assert make().resolve_url(link) == expected


def test_short_link_is_followed_to_the_video():
    routes = {SHORT: redirect(f"{URL}?_r=1")}
    assert make(routes=routes).resolve_url(SHORT) == URL


def test_text_without_a_link_is_rejected():
    with pytest.raises(InvalidLinkError):
        make().resolve_url("hello")


def test_expired_short_link_says_so():
    home = "https://www.tiktok.com/"
    routes = {SHORT: redirect(f"{home}?_r=1"), home: httpx.Response(200)}
    with pytest.raises(InvalidLinkError, match="expired"):
        make(routes=routes).resolve_url(SHORT)


def test_short_link_to_a_photo_post_is_reported_as_photos():
    routes = {SHORT: redirect("https://www.tiktok.com/@user/photo/123")}
    with pytest.raises(PhotoPostError):
        make(routes=routes).resolve_url(SHORT)


def test_short_link_never_leaves_tiktok():
    # http_client fails the test if evil.example is requested.
    routes = {SHORT: redirect("https://evil.example/@user/video/123")}
    with pytest.raises(InvalidLinkError):
        make(routes=routes).resolve_url(SHORT)


@pytest.mark.parametrize("answer", [httpx.Response(403), httpx.ConnectError("down")])
def test_unresolvable_short_link_is_still_tried(answer):
    assert make(routes={SHORT: answer}).resolve_url(SHORT) == SHORT


# --- Downloading directly from TikTok ------------------------------------


def test_downloads_best_quality_by_default(tmp_path):
    result = make().download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"bytevc1_1080p")
    assert result.path.name == "A_title.mp4"
    assert result.info.author == "Some Author"


def test_can_prefer_the_widely_playable_format(tmp_path):
    result = make().download(URL, tmp_path, prefer_h264=True)
    assert result.path.read_bytes() == mp4(b"h264_540p")


def test_falls_back_to_other_format_when_h264_is_missing(tmp_path):
    result = make(fake_ydl(formats=[HEVC])).download(URL, tmp_path, prefer_h264=True)
    assert result.path.read_bytes() == mp4(b"bytevc1_1080p")


def test_never_picks_the_watermarked_version(tmp_path):
    result = make(fake_ydl(formats=[H264, WATERMARKED])).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"h264_540p")


def test_picks_a_smaller_version_to_stay_under_the_limit(tmp_path):
    result = make().download(URL, tmp_path, max_bytes=5_000)
    assert result.path.read_bytes() == mp4(b"h264_540p")


def test_reports_video_too_large_for_the_limit(tmp_path):
    with pytest.raises(VideoTooLargeError):
        make().download(URL, tmp_path, max_bytes=100)
    assert list(tmp_path.iterdir()) == []


def test_stops_when_unknown_size_turns_out_too_large(tmp_path):
    unknown = {**H264, "filesize": None}
    ydl = fake_ydl(formats=[unknown], body=b"x" * 500)
    with pytest.raises(VideoTooLargeError):
        make(ydl).download(URL, tmp_path, max_bytes=100)


def test_audio_only_post_is_reported_as_photos_if_backup_has_no_video_either(tmp_path):
    scraper = make(fake_ydl(formats=[AUDIO]), {TIKWM: httpx.Response(503)})
    with pytest.raises(PhotoPostError):
        scraper.download(URL, tmp_path)


def test_backup_is_asked_when_tiktok_only_offers_audio(tmp_path):
    routes = {
        TIKWM: httpx.Response(200, json=tikwm_reply()),
        "https://cdn.example/hdplay.mp4": video_response(b"a video after all"),
    }
    result = make(fake_ydl(formats=[AUDIO]), routes).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"a video after all")


def version(name, codec, width, height, bitrate):
    return {
        "format_id": name, "vcodec": codec, "acodec": "aac",
        "width": width, "height": height, "tbr": bitrate, "filesize": bitrate * 1_000,
    }


def test_best_quality_means_most_detail_not_newest_codec(tmp_path):
    # Real numbers from a post where yt-dlp ranks the heavily compressed one higher.
    formats = [version("clear", "h264", 540, 960, 957), version("squeezed", "h265", 540, 960, 294)]
    result = make(fake_ydl(formats=formats)).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"clear")


def test_resolution_matters_more_than_bitrate(tmp_path):
    formats = [version("540p", "h264", 576, 1024, 1636), version("1080p", "h265", 1080, 1920, 1255)]
    result = make(fake_ydl(formats=formats)).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"1080p")


def test_never_picks_the_unplayable_codec(tmp_path):
    unplayable = {**HEVC, "format_id": "bytevc2_1080p", "vcodec": "bytevc2"}
    result = make(fake_ydl(formats=[H264, unplayable])).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"h264_540p")


def test_same_title_does_not_overwrite_an_earlier_video(tmp_path):
    (tmp_path / "A_title.mp4").write_bytes(b"another video")
    result = make().download(URL, tmp_path)
    assert (tmp_path / "A_title.mp4").read_bytes() == b"another video"
    assert result.path.name == "A_title_123.mp4"


def test_custom_filename_is_used(tmp_path):
    result = make().download(URL, tmp_path / "new", filename="mine.mp4")
    assert result.path == tmp_path / "new" / "mine.mp4"


def test_progress_is_reported(tmp_path):
    seen = []
    make().download(URL, tmp_path, on_progress=lambda done, total: seen.append((done, total)))
    assert seen == [(len(mp4(b"bytevc1_1080p")), 9_000)]


def test_tries_the_next_version_when_one_is_an_empty_stub(tmp_path):
    ydl = fake_ydl(stubs=["bytevc1_1080p"])
    result = make(ydl).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"h264_540p")


def test_uses_backup_when_every_direct_version_is_a_stub(tmp_path):
    ydl = fake_ydl(stubs=["bytevc1_1080p", "h264_540p"])
    routes = {
        TIKWM: httpx.Response(200, json=tikwm_reply()),
        "https://cdn.example/hdplay.mp4": video_response(b"from backup"),
    }
    result = make(ydl, routes).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"from backup")


# --- Backup service ------------------------------------------------------


def test_uses_backup_when_tiktok_blocks_us(tmp_path, caplog):
    scraper = tikwm_only(tikwm_reply(), hdplay=video_response(b"from backup"))
    result = scraper.download(URL, tmp_path)
    assert "backup service" in caplog.text and BLOCKED in caplog.text
    assert result.path.read_bytes() == mp4(b"from backup")
    assert result.info.video_id == "123"


def test_backup_prefers_playable_file_when_asked(tmp_path):
    scraper = tikwm_only(tikwm_reply(), play=video_response(b"playable"))
    assert scraper.download(URL, tmp_path, prefer_h264=True).path.read_bytes() == mp4(b"playable")


def test_backup_accepts_relative_file_links(tmp_path):
    routes = {
        TIKWM: httpx.Response(200, json=tikwm_reply(hdplay="/video/123.mp4")),
        "https://www.tikwm.com/video/123.mp4": video_response(b"relative"),
    }
    scraper = make(fake_ydl(error=BLOCKED), routes)
    assert scraper.download(URL, tmp_path).path.read_bytes() == mp4(b"relative")


def test_backup_reports_photo_posts(tmp_path):
    with pytest.raises(PhotoPostError):
        tikwm_only(tikwm_reply(images=["a.jpg"])).download(URL, tmp_path)


def test_backup_respects_the_size_limit(tmp_path):
    with pytest.raises(VideoTooLargeError):
        tikwm_only(tikwm_reply()).download(URL, tmp_path, max_bytes=100)


def test_backup_stops_when_file_is_larger_than_declared(tmp_path):
    scraper = tikwm_only(
        tikwm_reply(size=0, hd_size=0),
        hdplay=video_response(b"x" * 500),
        play=video_response(b"x" * 400),
    )
    with pytest.raises(VideoTooLargeError):
        scraper.download(URL, tmp_path, max_bytes=100)
    assert list(tmp_path.iterdir()) == []


def test_backup_tries_its_other_file_when_one_is_a_stub(tmp_path):
    scraper = tikwm_only(tikwm_reply(), play=stub_response(), hdplay=video_response(b"good"))
    result = scraper.download(URL, tmp_path, prefer_h264=True)
    assert result.path.read_bytes() == mp4(b"good")


def test_stub_is_never_delivered_as_a_video(tmp_path):
    scraper = tikwm_only(tikwm_reply(), play=stub_response(), hdplay=stub_response())
    with pytest.raises(TikTokScraperError):
        scraper.download(URL, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_backup_gets_extra_time_to_answer(tmp_path):
    waits = []

    def slow_service(request):
        waits.append(request.extensions["timeout"]["read"])
        return httpx.Response(503)

    client = httpx.Client(transport=httpx.MockTransport(slow_service), timeout=10)
    scraper = TikTokScraper(timeout=10, client=client, ydl_class=fake_ydl(error=BLOCKED))
    with pytest.raises(TikTokScraperError):
        scraper.download(URL, tmp_path)
    assert waits == [20]


def test_error_page_is_never_saved_as_a_video(tmp_path):
    page = httpx.Response(200, html="<html>blocked</html>")
    with pytest.raises(TikTokScraperError):
        tikwm_only(tikwm_reply(play=None), hdplay=page).download(URL, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, json={"code": -1, "msg": "Url parsing is failed!"}),
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json=["unexpected"]),
        httpx.Response(503),
        httpx.ConnectError("down"),
    ],
)
def test_explains_when_both_methods_fail(tmp_path, answer):
    scraper = make(fake_ydl(error=BLOCKED), {TIKWM: answer})
    with pytest.raises(TikTokScraperError) as failure:
        scraper.download(URL, tmp_path)
    assert BLOCKED in str(failure.value)


REGION_LOCKED = "[TikTok] 123: Video not available, status code 10231; please report this"


def test_region_lock_is_reported_when_backup_fails_too(tmp_path):
    scraper = make(fake_ydl(error=REGION_LOCKED), {TIKWM: httpx.Response(503)})
    with pytest.raises(RegionLockedError):
        scraper.download(URL, tmp_path)


def test_backup_can_still_get_a_region_locked_video(tmp_path):
    routes = {
        TIKWM: httpx.Response(200, json=tikwm_reply()),
        "https://cdn.example/hdplay.mp4": video_response(b"from backup"),
    }
    result = make(fake_ydl(error=REGION_LOCKED), routes).download(URL, tmp_path)
    assert result.path.read_bytes() == mp4(b"from backup")


def test_refusal_by_the_backup_names_the_reason(tmp_path):
    scraper = make(fake_ydl(error=BLOCKED), {TIKWM: httpx.Response(403)})
    with pytest.raises(TikTokScraperError, match="HTTP 403"):
        scraper.download(URL, tmp_path)


def test_gives_up_when_time_runs_out(tmp_path, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(scraper_module, "monotonic", lambda: clock[0])

    def stall():
        clock[0] += 1_000

    # http_client fails the test if the backup is tried after time is up.
    scraper = make(fake_ydl(on_download=stall))
    with pytest.raises(TikTokScraperError, match="too long"):
        scraper.download(URL, tmp_path, time_limit=40)


def test_slow_tiktok_leaves_time_for_the_backup(tmp_path, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(scraper_module, "monotonic", lambda: clock[0])

    def slow():
        clock[0] += 30

    routes = {
        TIKWM: httpx.Response(200, json=tikwm_reply()),
        "https://cdn.example/hdplay.mp4": video_response(b"from backup"),
    }
    scraper = make(fake_ydl(on_download=slow), routes)
    assert scraper.download(URL, tmp_path, time_limit=40).path.read_bytes() == mp4(b"from backup")


def test_slow_tiktok_and_failing_backup_is_reported_as_slow(tmp_path, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(scraper_module, "monotonic", lambda: clock[0])

    def slow():
        clock[0] += 30

    scraper = make(fake_ydl(on_download=slow), {TIKWM: httpx.Response(503)})
    with pytest.raises(TimeLimitError):
        scraper.download(URL, tmp_path, time_limit=40)


def test_backup_download_also_respects_the_time_limit(tmp_path, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(scraper_module, "monotonic", lambda: clock[0])

    def serve(request):
        if request.url.host == "www.tikwm.com":
            return httpx.Response(200, json=tikwm_reply())
        clock[0] += 1_000
        return video_response(b"late")

    client = httpx.Client(transport=httpx.MockTransport(serve))
    scraper = TikTokScraper(client=client, ydl_class=fake_ydl(error=BLOCKED))
    with pytest.raises(TikTokScraperError, match="too long"):
        scraper.download(URL, tmp_path, time_limit=40)


# --- Info ----------------------------------------------------------------


def test_info_comes_from_tiktok_without_downloading():
    info = make().get_video_info(URL)
    assert (info.video_id, info.duration, info.width, info.height) == ("123", 10, 576, 1024)


def test_info_falls_back_to_backup():
    info = tikwm_only(tikwm_reply()).get_video_info(URL)
    assert info.description == "A title"
    assert info.video_url == "https://cdn.example/hdplay.mp4"
