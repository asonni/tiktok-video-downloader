import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from bot.app import create_app
from bot.config import Settings, SettingsError
from bot.fallback import WORK_SECONDS, HelpLine, Job, OtherCopy, WaitingRoom, WrongTokenError, help_out
from bot.handler import Bot
from bot.telegram import TelegramClient
from downloader.scraper import TikTokScraper
from tests.fakes import AUDIO, fake_ydl, http_client
from tests.test_bot import BACKUP_DOWN, OWNER, SETTINGS, TOKEN, URL, FakeTelegramServer, message

LOCKED = "[TikTok] 123: Video not available, status code 10231"
JOB = Job(url=URL, chat_id=OWNER, message_id=7)
EU = "https://eu.example"
US = "https://us.example"


class Helper:
    def __init__(self, name, result, log):
        self.name, self.result, self.log = name, result, log

    def deliver(self, job):
        self.log.append((self.name, job))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def server():
    return FakeTelegramServer()


@pytest.fixture
def make_bot(server):
    def make(ydl=None, helpers=()):
        telegram = TelegramClient(TOKEN, httpx.Client(transport=httpx.MockTransport(server)))
        scraper = lambda: TikTokScraper(  # noqa: E731
            client=http_client(BACKUP_DOWN), ydl_class=ydl or fake_ydl()
        )
        return Bot(SETTINGS, telegram, scraper, helpers)

    return make


# --- Order of the attempts -----------------------------------------------


def test_helpers_are_asked_in_order_until_one_succeeds(make_bot, server):
    log = []
    helpers = [Helper("eu", False, log), Helper("mac", True, log), Helper("spare", True, log)]
    make_bot(fake_ydl(error=LOCKED), helpers).handle(message())
    assert log == [("eu", JOB), ("mac", JOB)]
    assert server.replies == []


def test_helpers_are_left_alone_when_the_first_attempt_works(make_bot):
    log = []
    make_bot(helpers=[Helper("eu", True, log)]).handle(message())
    assert log == []


def test_user_hears_the_reason_when_nobody_can_get_it(make_bot, server):
    helpers = [Helper("eu", False, []), Helper("mac", False, [])]
    make_bot(fake_ydl(error=LOCKED), helpers).handle(message())
    assert "some countries" in server.replies[0]


def test_a_crashing_helper_does_not_stop_the_next_one(make_bot, server):
    log = []
    helpers = [Helper("eu", RuntimeError("bug"), log), Helper("mac", True, log)]
    make_bot(fake_ydl(error=LOCKED), helpers).handle(message())
    assert [name for name, _ in log] == ["eu", "mac"]
    assert server.replies == []


def test_helpers_are_not_asked_about_posts_nobody_can_send(make_bot, server):
    log = []
    make_bot(fake_ydl(formats=[AUDIO]), [Helper("eu", True, log)]).handle(message())
    assert log == []
    assert "photo post" in server.replies[0]


def test_helpers_are_not_asked_when_only_telegram_failed(make_bot, server):
    log = []
    server.failures["sendVideo"] = "Bad Request"
    make_bot(helpers=[Helper("eu", True, log)]).handle(message())
    assert log == []


def test_a_helping_copy_gets_longer_than_the_first_one(server):
    # Telegram isn't waiting for it, and a home connection can be slow.
    limits = []

    class Scraper(TikTokScraper):
        def download(self, url, output_dir, **options):
            limits.append(options["time_limit"])
            return super().download(url, output_dir, **options)

    telegram = TelegramClient(TOKEN, httpx.Client(transport=httpx.MockTransport(server)))
    bot = Bot(SETTINGS, telegram, lambda: Scraper(client=http_client({}), ydl_class=fake_ydl()))
    bot.handle(message())
    assert bot.try_to_deliver(JOB)
    first, helping = limits
    assert first <= 45
    assert helping >= 100
    assert WORK_SECONDS >= helping + 60  # Leaves time to send it, too.


# --- Asking the other hosted copy ----------------------------------------


def other_copy(*answers, clock=None):
    """OtherCopy talking to a server that gives these answers in turn."""
    seconds, requests = [0], []
    remaining = list(answers)

    def reply(request):
        requests.append(request)
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def sleep(duration):
        seconds[0] += duration

    client = httpx.Client(transport=httpx.MockTransport(reply))
    return OtherCopy(EU, "secret", client, sleep, lambda: seconds[0]), requests


@pytest.mark.parametrize("sent", [True, False])
def test_other_copy_reports_whether_it_sent_the_video(sent):
    copy, requests = other_copy(httpx.Response(200, json={"sent": sent}))
    assert copy.deliver(JOB) is sent
    assert str(requests[0].url) == f"{EU}/handover"
    assert requests[0].headers["X-Handover-Secret"] == "secret"


def test_waits_for_a_sleeping_copy_to_wake_up():
    copy, requests = other_copy(
        httpx.Response(200, html="<html>Starting...</html>"),
        httpx.Response(503),
        httpx.ConnectError("not yet"),
        httpx.Response(200, json={"sent": True}),
    )
    assert copy.deliver(JOB) is True
    assert len(requests) == 4


def test_gives_up_on_a_copy_that_never_wakes_up():
    copy, requests = other_copy(httpx.Response(503))
    assert copy.deliver(JOB) is False
    assert len(requests) < 30


@pytest.mark.parametrize("answer", [httpx.Response(403), httpx.ReadTimeout("slow")])
def test_does_not_ask_twice_when_it_cannot_help_or_may_be_working(answer):
    copy, requests = other_copy(answer)
    assert copy.deliver(JOB) is False
    assert len(requests) == 1


# --- Waiting for the Mac --------------------------------------------------


def test_moves_on_at_once_when_the_mac_is_not_connected():
    started = time.monotonic()
    assert WaitingRoom().deliver(JOB) is False
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("sent", [True, False])
def test_mac_collects_the_job_and_reports_back(sent):
    room = WaitingRoom()
    room.next(0)  # The Mac has checked in.
    results = []
    asking = threading.Thread(target=lambda: results.append(room.deliver(JOB, timeout=5)))
    asking.start()
    job = room.next(5)
    assert (job["url"], job["chat_id"], job["message_id"]) == (URL, OWNER, 7)
    room.done(job["id"], sent)
    asking.join(5)
    assert results == [sent]


def test_mac_is_forgotten_after_it_stops_checking_in():
    now = [0]
    room = WaitingRoom(clock=lambda: now[0])
    room.next(0)
    now[0] = 60
    assert room.deliver(JOB, timeout=5) is False


def test_mac_that_vanished_while_waiting_is_not_counted_as_connected():
    # The end of a request says nothing about whether the Mac is still there.
    now = [0]
    room = WaitingRoom(clock=lambda: now[0])
    threading.Timer(0.02, lambda: now.__setitem__(0, 25)).start()
    room.next(0.1)
    now[0] = 45
    asked = time.monotonic()
    assert room.deliver(JOB, timeout=1) is False
    assert time.monotonic() - asked < 0.5  # Didn't wait for a Mac that is gone.


def test_abandoned_job_is_not_handed_out_later():
    room = WaitingRoom()
    room.next(0)
    assert room.deliver(JOB, timeout=0.05) is False
    assert room.next(0) is None


# --- Web addresses ---------------------------------------------------------

SECRET = {"X-Handover-Secret": SETTINGS.handover_secret}
BODY = {"url": URL, "chat_id": OWNER, "message_id": 7}


@pytest.mark.parametrize("path", ["/handover", "/helper/next", "/helper/done"])
@pytest.mark.parametrize("headers", [{}, {"X-Handover-Secret": SETTINGS.webhook_secret}])
def test_handover_addresses_refuse_strangers(make_bot, server, path, headers):
    web = TestClient(create_app(SETTINGS, make_bot(), WaitingRoom()))
    body = {**BODY, "id": "1", "sent": True}
    assert web.post(path, json=body, headers=headers).status_code == 403
    assert server.calls == []


def test_handover_sends_the_video(make_bot, server):
    web = TestClient(create_app(SETTINGS, make_bot(), WaitingRoom()))
    assert web.post("/handover", json=BODY, headers=SECRET).json() == {"sent": True}
    assert len(server.sent("sendVideo")) == 1


def test_failed_handover_stays_quiet_and_goes_no_further(make_bot, server):
    log = []
    bot = make_bot(fake_ydl(error=LOCKED), [Helper("another", True, log)])
    web = TestClient(create_app(SETTINGS, bot, WaitingRoom()))
    assert web.post("/handover", json=BODY, headers=SECRET).json() == {"sent": False}
    assert log == []  # Or two copies could pass a job back and forth forever.
    assert server.replies == []


def test_secrets_differ_and_hide_the_token():
    assert SETTINGS.handover_secret != SETTINGS.webhook_secret
    assert TOKEN not in SETTINGS.handover_secret


def test_fallback_address_setting():
    env = {"TELEGRAM_BOT_TOKEN": TOKEN}
    assert Settings.from_env(env).fallback_url == ""
    assert Settings.from_env({**env, "FALLBACK_URL": f" {EU}/ "}).fallback_url == EU
    with pytest.raises(SettingsError):
        Settings.from_env({**env, "FALLBACK_URL": "http://eu.example"})


# --- The Mac's side ----------------------------------------------------------


class Stop(Exception):
    """Ends the otherwise endless loop."""


class FakeLine:
    address = US

    def __init__(self, *answers):
        self.answers, self.reports = list(answers), []

    def next(self):
        answer = self.answers.pop(0) if self.answers else Stop()
        if isinstance(answer, Exception):
            raise answer
        return answer

    def done(self, job_id, sent):
        self.reports.append((job_id, sent))


def work(bot, *answers):
    line, pauses = FakeLine(*answers), []
    try:
        help_out(bot, line, pauses.append)
        return line, pauses, True
    except Stop:
        return line, pauses, False


def test_mac_sends_what_it_is_given_and_reports(make_bot, server):
    line, _, _ = work(make_bot(), None, {"id": "a", **BODY})
    assert line.reports == [("a", True)]
    assert len(server.sent("sendVideo")) == 1


def test_mac_reports_failures_too(make_bot):
    line, _, _ = work(make_bot(fake_ydl(error=LOCKED)), {"id": "a", **BODY})
    assert line.reports == [("a", False)]


def test_mac_keeps_trying_while_offline_and_logs_it_once(make_bot, caplog):
    down = httpx.ConnectError("down")
    _, pauses, _ = work(make_bot(), *[down] * 5, None, down)
    assert pauses == [5, 10, 20, 40, 60, 5]
    assert caplog.text.count("Can't reach") == 2


def test_mac_stops_when_the_token_does_not_match(make_bot):
    _, pauses, stopped = work(make_bot(), WrongTokenError())
    assert stopped and pauses == []


# --- All three together ------------------------------------------------------


def test_us_then_frankfurt_then_mac(make_bot, server):
    locked = fake_ydl(error=LOCKED)
    frankfurt = TestClient(create_app(SETTINGS, make_bot(locked), WaitingRoom()))
    room = WaitingRoom()
    helpers = [OtherCopy(EU, SETTINGS.handover_secret, frankfurt), room]
    us = TestClient(create_app(SETTINGS, make_bot(locked, helpers), room))

    line = HelpLine(US, SETTINGS.handover_secret, us)
    line.next(wait=0)
    threading.Thread(target=help_out, args=(make_bot(), line), daemon=True).start()

    headers = {"X-Telegram-Bot-Api-Secret-Token": SETTINGS.webhook_secret}
    assert us.post("/webhook", json=message(), headers=headers).status_code == 200
    assert len(server.sent("sendVideo")) == 1
    assert server.replies == []
