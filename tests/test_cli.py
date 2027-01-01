import httpx
import pytest
from click.testing import CliRunner

from downloader import cli
from downloader.scraper import VideoScraper
from tests.fakes import AUDIO, fake_ydl, http_client, mp4

URL = "https://www.tiktok.com/@user/video/123"


@pytest.fixture
def run(monkeypatch):
    def run(*args, ydl=None):
        monkeypatch.setattr(
            cli,
            "VideoScraper",
            lambda timeout: VideoScraper(
                timeout,
                http_client({"https://www.tikwm.com/api/": httpx.Response(503)}),
                ydl or fake_ydl(),
            ),
        )
        return CliRunner().invoke(cli.main, args)

    return run


def test_saves_the_video(run, tmp_path):
    result = run(URL, "-o", str(tmp_path))
    assert result.exit_code == 0, result.output
    assert "Downloaded" in result.output
    assert (tmp_path / "A_title.mp4").read_bytes() == mp4(b"bytevc1_1080p")


def test_custom_name(run, tmp_path):
    assert run(URL, "-o", str(tmp_path), "-f", "mine").exit_code == 0
    assert (tmp_path / "mine.mp4").exists()


def test_info_shows_details_without_saving(run, tmp_path):
    result = run(URL, "--info", "-o", str(tmp_path))
    assert result.exit_code == 0, result.output
    assert "Some Author" in result.output
    assert list(tmp_path.iterdir()) == []


def test_info_does_not_invent_a_resolution(run):
    result = run(URL, "--info", ydl=fake_ydl(size=(None, None)))
    assert "0x0" not in result.output and "unknown" in result.output


def test_titles_with_square_brackets_are_shown_as_written(run, tmp_path):
    result = run(URL, "-o", str(tmp_path), "-f", "[bold]x")
    assert result.exit_code == 0, result.output
    assert "[bold]x.mp4" in result.output.replace("\n", "")


def test_problems_are_explained(run, tmp_path):
    result = run(URL, "-o", str(tmp_path), ydl=fake_ydl(formats=[AUDIO]))
    assert result.exit_code == 1
    assert "photo post" in result.output
