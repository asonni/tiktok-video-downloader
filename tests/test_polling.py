import pytest

from bot.polling import poll
from bot.telegram import TelegramError


class Stop(Exception):
    """Ends the otherwise endless loop."""


class FakeTelegram:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.offsets = []
        self.webhooks_removed = 0

    def delete_webhook(self):
        self.webhooks_removed += 1

    def get_updates(self, offset):
        self.offsets.append(offset)
        answer = self.answers.pop(0) if self.answers else Stop()
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeBot:
    def __init__(self):
        self.handled = []

    def handle(self, update):
        self.handled.append(update["update_id"])


def run(*answers):
    telegram, bot, pauses = FakeTelegram(*answers), FakeBot(), []
    try:
        poll(bot, telegram, pauses.append)
        stopped = True
    except Stop:
        stopped = False
    return telegram, bot, pauses, stopped


def test_handles_messages_in_order_and_only_once():
    telegram, bot, _, _ = run([{"update_id": 5}, {"update_id": 6}], [], [{"update_id": 7}])
    assert bot.handled == [5, 6, 7]
    # Asking from 7 onwards tells Telegram that 5 and 6 are done.
    assert telegram.offsets == [None, 7, 7, 8]


def test_takes_over_from_the_hosted_bot():
    assert run([])[0].webhooks_removed == 1


def test_waits_longer_and_longer_while_offline_then_recovers(caplog):
    down = TelegramError("getUpdates: ConnectError")
    _, bot, pauses, _ = run(*[down] * 6, [{"update_id": 1}], down)
    assert pauses == [5, 10, 20, 40, 60, 60, 5]
    assert bot.handled == [1]
    # One line per outage, not one per attempt.
    assert caplog.text.count("Can't reach Telegram") == 2


@pytest.mark.parametrize("code", [401, 404, 409])
def test_stops_when_retrying_cannot_help(code, caplog):
    _, _, pauses, stopped = run(TelegramError("getUpdates: no", code))
    assert stopped
    assert pauses == []
    assert "Stopping" in caplog.text
