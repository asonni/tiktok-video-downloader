import json
import logging
import traceback

import httpx
import pytest
from fastapi.testclient import TestClient

from bot import set_webhook
from bot.app import app_from_environment, create_app
from bot.config import Settings, SettingsError
from bot.fallback import WaitingRoom
from bot.handler import MAX_VIDEO_BYTES, Bot, make_caption
from bot.telegram import TelegramClient, TelegramError
from downloader.scraper import TikTokScraper, TimeLimitError, VideoInfo
from tests.fakes import AUDIO, BLOCKED, H264, fake_ydl, http_client

TOKEN = "123456:test-token"
OWNER = 42
STRANGER = 666
URL = "https://www.tiktok.com/@user/video/123"
BACKUP_DOWN = {"https://www.tikwm.com/api/": httpx.Response(503)}
SETTINGS = Settings(token=TOKEN, allowed_user_ids=frozenset({OWNER}))


class FakeTelegramServer:
    """Records Bot API calls and answers like api.telegram.org."""

    def __init__(self):
        self.calls = []
        self.failures = {}

    def __call__(self, request):
        prefix, method = request.url.path.rsplit("/", 1)
        assert (request.url.host, prefix) == ("api.telegram.org", f"/bot{TOKEN}")
        body = request.read()
        if request.headers["content-type"] == "application/json":
            body = json.loads(body)
        self.calls.append((method, body))
        failure = self.failures.get(method)
        if isinstance(failure, Exception):
            raise failure
        if failure:
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": failure})
        return httpx.Response(200, json={"ok": True, "result": {"url": "https://x.example"}})

    def sent(self, method):
        return [body for name, body in self.calls if name == method]

    @property
    def replies(self):
        return [body["text"] for body in self.sent("sendMessage")]


@pytest.fixture
def server():
    return FakeTelegramServer()


@pytest.fixture
def telegram(server):
    return TelegramClient(TOKEN, httpx.Client(transport=httpx.MockTransport(server)))


@pytest.fixture
def make_bot(telegram):
    def make(ydl=None, routes=None):
        return Bot(
            SETTINGS,
            telegram,
            lambda: TikTokScraper(client=http_client(routes or {}), ydl_class=ydl or fake_ydl()),
        )

    return make


def message(text=URL, user=OWNER, update_id=1, chat_type="private", **extra):
    return {
        "update_id": update_id,
        "message": {
            "message_id": 7,
            "from": {"id": user},
            "chat": {"id": user, "type": chat_type},
            **({"text": text} if text is not None else {}),
            **extra,
        },
    }


# --- Settings ------------------------------------------------------------


def test_settings_from_environment():
    env = {"TELEGRAM_BOT_TOKEN": f" {TOKEN}\n", "ALLOWED_USER_IDS": "42, 43 44"}
    settings = Settings.from_env(env)
    assert settings.token == TOKEN
    assert settings.allowed_user_ids == {42, 43, 44}


def test_nobody_is_allowed_by_default():
    assert Settings.from_env({"TELEGRAM_BOT_TOKEN": TOKEN}).allowed_user_ids == frozenset()


@pytest.mark.parametrize(
    "env", [{}, {"TELEGRAM_BOT_TOKEN": TOKEN, "ALLOWED_USER_IDS": "@username"}]
)
def test_bad_settings_are_refused(env):
    with pytest.raises(SettingsError):
        Settings.from_env(env)


def test_secrets_stay_out_of_printed_settings():
    assert TOKEN not in repr(SETTINGS)
    assert TOKEN not in SETTINGS.webhook_secret
    # Telegram allows 1-256 of these characters.
    assert SETTINGS.webhook_secret.isalnum() and len(SETTINGS.webhook_secret) == 64


# --- What the bot does ---------------------------------------------------


def test_sends_the_video_back(make_bot, server):
    make_bot().handle(message(f"check {URL}"))
    [upload] = server.sent("sendVideo")
    assert b"h264_540p" in upload  # The widely playable version.
    assert b"Some Author" in upload
    assert b'name="supports_streaming"' in upload
    assert server.sent("sendChatAction")[0] == {"chat_id": OWNER, "action": "upload_video"}
    assert server.replies == []


def test_reads_links_from_captions(make_bot, server):
    make_bot().handle(message(None, caption=URL))
    assert len(server.sent("sendVideo")) == 1


def test_strangers_only_learn_their_own_id(make_bot, server):
    make_bot().handle(message(user=STRANGER))
    assert server.sent("sendVideo") == []
    [reply] = server.replies
    assert str(STRANGER) in reply
    assert str(OWNER) not in reply


@pytest.mark.parametrize("user", [OWNER, STRANGER])
def test_stays_silent_in_groups(make_bot, server, user):
    make_bot().handle(message(user=user, chat_type="group"))
    assert server.calls == []


@pytest.mark.parametrize("text", ["/start", "/help", "hello", None])
def test_explains_itself_without_a_link(make_bot, server, text):
    make_bot().handle(message(text))
    assert "TikTok" in server.replies[0]


@pytest.mark.parametrize(
    "update", [{}, {"update_id": 1}, {"update_id": 1, "edited_message": {}}, message(**{"from": None})]
)
def test_ignores_updates_it_does_not_understand(make_bot, server, update):
    make_bot().handle(update)
    assert server.calls == []


def test_repeated_update_is_handled_once(make_bot, server):
    bot = make_bot()
    bot.handle(message(update_id=5))
    bot.handle(message(update_id=5))
    bot.handle(message(update_id=6))
    assert len(server.sent("sendVideo")) == 2


@pytest.mark.parametrize(
    ("ydl", "expected"),
    [
        (fake_ydl(formats=[AUDIO]), "photo post"),
        (fake_ydl(formats=[{**H264, "filesize": MAX_VIDEO_BYTES + 1}]), "50 MB"),
    ],
)
def test_explains_posts_it_cannot_send(make_bot, server, ydl, expected):
    make_bot(ydl, BACKUP_DOWN).handle(message())
    assert expected in server.replies[0]


def test_explains_region_locked_videos(make_bot, server):
    locked = fake_ydl(error="[TikTok] 123: Video not available, status code 10231")
    make_bot(locked, BACKUP_DOWN).handle(message())
    assert "some countries" in server.replies[0]


def test_logs_every_video_sent(make_bot, caplog):
    caplog.set_level(logging.INFO)
    make_bot().handle(message())
    assert "Video sent: 123" in caplog.text


def test_explains_expired_links(make_bot, server):
    short = "https://vm.tiktok.com/abc123"
    make_bot(routes={short: httpx.Response(200)}).handle(message(short))
    assert "expired" in server.replies[0]


def test_failure_details_go_to_the_log_not_the_chat(make_bot, server, caplog):
    make_bot(fake_ydl(error=BLOCKED), BACKUP_DOWN).handle(message())
    [reply] = server.replies
    assert "couldn't download" in reply
    assert BLOCKED not in reply
    assert BLOCKED in caplog.text


def test_says_so_when_telegram_refuses_the_video(make_bot, server):
    server.failures["sendVideo"] = "Request Entity Too Large"
    make_bot().handle(message())
    assert "couldn't send" in server.replies[0]


def test_does_not_claim_failure_when_telegram_is_only_slow(make_bot, server):
    server.failures["sendVideo"] = httpx.ReadTimeout("slow")
    make_bot().handle(message())
    assert "may still arrive" in server.replies[0]


def test_limits_every_download_and_explains_slow_ones(telegram, server):
    asked = {}

    class SlowScraper(TikTokScraper):
        def download(self, url, output_dir, **options):
            asked.update(options)
            raise TimeLimitError()

    Bot(SETTINGS, telegram, SlowScraper).handle(message())
    assert asked["max_bytes"] < 50_000_000
    # Telegram repeats a message that isn't answered in about a minute.
    assert asked["time_limit"] <= 45
    assert "too long" in server.replies[0]


def test_unexpected_errors_are_contained(make_bot, server, caplog):
    def explode():
        raise RuntimeError("surprise")

    make_bot(fake_ydl(on_download=explode)).handle(message())
    assert "went wrong" in server.replies[0]
    assert "surprise" in caplog.text


def test_survives_telegram_being_down(make_bot, server):
    for method in ("sendVideo", "sendMessage", "sendChatAction"):
        server.failures[method] = httpx.ConnectError("down")
    make_bot().handle(message())  # Must not raise, or Telegram resends forever.


def info(**changes):
    values = dict(
        video_id="1", author="Me", description="Hi", video_url="", duration=1, width=1, height=1
    )
    return VideoInfo(**{**values, **changes})


def test_caption_names_the_author():
    assert make_caption(info()) == "Me\nHi"
    assert make_caption(info(description="")) == "Me"


def test_caption_says_which_copy_sent_the_video():
    assert make_caption(info(), "Frankfurt") == "Me\nHi\n\nSent by: Frankfurt"
    assert make_caption(info(description=""), "US") == "Me\n\nSent by: US"


def test_long_titles_make_room_for_the_note():
    caption = make_caption(info(description="😂" * 2000), "Mac mini")
    assert len(caption.encode("utf-16-le")) // 2 <= 1024
    assert caption.endswith("😂\n\nSent by: Mac mini")


def test_videos_carry_the_name_of_this_copy(telegram, server):
    settings = Settings(TOKEN, frozenset({OWNER}), copy_name="Frankfurt")
    scraper = lambda: TikTokScraper(client=http_client({}), ydl_class=fake_ydl())  # noqa: E731
    Bot(settings, telegram, scraper).handle(message())
    assert b"Sent by: Frankfurt" in server.sent("sendVideo")[0]


def test_copy_name_setting():
    env = {"TELEGRAM_BOT_TOKEN": TOKEN}
    assert Settings.from_env(env).copy_name == ""
    assert Settings.from_env({**env, "COPY_NAME": " US "}).copy_name == "US"


def test_caption_fits_telegrams_limit_counted_its_way():
    caption = make_caption(info(description="😂" * 2000))
    assert len(caption.encode("utf-16-le")) // 2 <= 1024
    assert caption.endswith("😂")


# --- Token safety --------------------------------------------------------


@pytest.mark.parametrize("failure", ["Bad Request", httpx.ConnectError(f"/bot{TOKEN}/x")])
def test_token_never_reaches_errors_or_logs(telegram, server, caplog, failure):
    caplog.set_level(logging.INFO)
    server.failures["sendMessage"] = failure
    with pytest.raises(TelegramError) as error:
        telegram.send_message(1, "hi")
    assert TOKEN not in "".join(traceback.format_exception(error.value))
    assert TOKEN not in caplog.text


# --- Collecting messages ourselves ---------------------------------------


def test_asks_telegram_for_new_messages(telegram, server):
    telegram.get_updates(None)
    telegram.get_updates(8)
    first, second = server.sent("getUpdates")
    assert "offset" not in first
    assert second["offset"] == 8
    assert second["allowed_updates"] == ["message"]


def test_keeps_waiting_messages_when_the_webhook_is_removed(telegram, server):
    telegram.delete_webhook()
    assert server.sent("deleteWebhook") == [{"drop_pending_updates": False}]


def test_errors_carry_telegrams_code(telegram, server):
    server.failures["getUpdates"] = "Conflict"
    with pytest.raises(TelegramError) as error:
        telegram.get_updates(None)
    assert error.value.code == 400


# --- Web app -------------------------------------------------------------


HEADER = "X-Telegram-Bot-Api-Secret-Token"


def test_webhook_accepts_telegram(make_bot, server):
    web = TestClient(create_app(SETTINGS, make_bot(), WaitingRoom()))
    answer = web.post("/webhook", json=message(), headers={HEADER: SETTINGS.webhook_secret})
    assert answer.status_code == 200
    assert len(server.sent("sendVideo")) == 1


@pytest.mark.parametrize("headers", [{}, {HEADER: "wrong"}, {HEADER: "é".encode()}, {HEADER: TOKEN}])
def test_webhook_refuses_anyone_else(make_bot, server, headers):
    web = TestClient(create_app(SETTINGS, make_bot(), WaitingRoom()))
    assert web.post("/webhook", json=message(), headers=headers).status_code == 403
    assert server.calls == []


def test_webhook_is_closed_until_configured():
    web = TestClient(create_app(None, None, None))
    assert web.get("/").json() == {"status": "not configured"}
    assert web.post("/webhook", json=message()).status_code == 503


def test_app_configures_itself_from_the_environment(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    assert TestClient(app_from_environment()).get("/").json() == {"status": "ok"}
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert TestClient(app_from_environment()).get("/").json() == {"status": "not configured"}


def test_home_page_reports_ready(make_bot):
    web = TestClient(create_app(SETTINGS, make_bot(), WaitingRoom()))
    assert web.get("/").json() == {"status": "ok"}
    assert web.get("/docs").status_code == 404


# --- Connecting Telegram -------------------------------------------------


def test_set_webhook_registers_the_address_and_secret(telegram, server):
    set_webhook.connect(SETTINGS, telegram, "https://bot.example/")
    [call] = server.sent("setWebhook")
    assert call["url"] == "https://bot.example/webhook"
    assert call["secret_token"] == SETTINGS.webhook_secret
    assert call["allowed_updates"] == ["message"]


def test_set_webhook_needs_https(telegram, server):
    with pytest.raises(ValueError):
        set_webhook.connect(SETTINGS, telegram, "http://bot.example")
    assert server.calls == []
