import json

import httpx
import pytest

from bot.config import Settings
from bot.handler import Bot
from bot.telegram import TelegramClient
from downloader.scraper import TikTokScraper
from tests.fakes import fake_ydl, http_client
from tests.test_bot import OWNER, STRANGER, TOKEN, URL, message

BOT_ID = 123456  # The first part of TOKEN.
AHMED = 7000000001
SETTINGS = Settings.from_env({"TELEGRAM_BOT_TOKEN": TOKEN, "ALLOWED_USER_IDS": f"{OWNER}"})


class FakeChat:
    """The owner's chat on Telegram's servers, which outlives any restart of the bot."""

    def __init__(self):
        self.messages = {}
        self.pinned = set()
        self.videos = []
        self.failing = set()

    def __call__(self, request):
        method = request.url.path.rsplit("/", 1)[1]
        body = request.read()
        if method in self.failing:
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "no"})
        if method == "sendVideo":
            self.videos.append(body)
            return self.answer(True)
        data = json.loads(body)
        message_id = data.get("message_id")
        if method == "sendMessage":
            message_id = max(self.messages, default=1000) + 1
            self.post(message_id, BOT_ID, data["text"], data["chat_id"])
            return self.answer(self.messages[message_id])
        if method == "pinChatMessage":
            self.pinned.add(message_id)
        elif method == "unpinChatMessage":
            self.pinned.discard(message_id)
        elif method == "deleteMessage":
            self.pinned.discard(message_id)
            del self.messages[message_id]
        elif method == "getChat":
            latest = max(self.pinned, default=None)
            return self.answer({"pinned_message": self.messages[latest]} if latest else {})
        return self.answer(True)

    def post(self, message_id, sender, text, chat_id=OWNER):
        self.messages[message_id] = {
            "message_id": message_id, "from": {"id": sender}, "text": text, "chat": {"id": chat_id},
        }

    @staticmethod
    def answer(result):
        return httpx.Response(200, json={"ok": True, "result": result})

    @property
    def last_reply(self):
        return list(self.messages.values())[-1]["text"]

    @property
    def pinned_texts(self):
        return [self.messages[i]["text"] for i in sorted(self.pinned)]


@pytest.fixture
def chat():
    return FakeChat()


@pytest.fixture
def start(chat):
    """Start the bot. Calling it again is a restart, which forgets everything in memory."""

    def start(settings=SETTINGS):
        telegram = TelegramClient(TOKEN, httpx.Client(transport=httpx.MockTransport(chat)))
        scraper = lambda: TikTokScraper(client=http_client({}), ydl_class=fake_ydl())  # noqa: E731
        bot, updates = Bot(settings, telegram, scraper), iter(range(1, 1000))

        def say(text, user=OWNER):
            bot.handle(message(text, user=user, update_id=next(updates)))
            return chat.last_reply

        say.bot = bot
        return say

    return start


def test_added_person_can_use_the_bot_at_once(start, chat):
    say = start()
    say(URL, user=AHMED)
    assert chat.videos == []
    assert "Ahmed" in say(f"/add {AHMED} Ahmed")
    say(URL, user=AHMED)
    assert len(chat.videos) == 1


def test_people_are_remembered_after_a_restart(start, chat):
    start()(f"/add {AHMED} Ahmed")
    start()(URL, user=AHMED)
    assert len(chat.videos) == 1


def test_removed_person_stays_out_after_a_restart(start, chat):
    say = start()
    say(f"/add {AHMED} Ahmed")
    assert "Ahmed" in say(f"/remove {AHMED}")
    say(URL, user=AHMED)
    start()(URL, user=AHMED)
    assert chat.videos == []


@pytest.mark.parametrize("who", ["Ahmed Ali", "ahmed ali", str(AHMED)])
def test_remove_accepts_the_name_or_the_id(start, chat, who):
    say = start()
    say(f"/add {AHMED} Ahmed Ali")
    say(f"/remove {who}")
    say(URL, user=AHMED)
    assert chat.videos == []


def test_people_shows_everyone(start):
    say = start()
    say(f"/add {AHMED} أحمد: أخي")
    say("/add 555")
    reply = say("/people")
    assert "أحمد: أخي" in reply and str(AHMED) in reply and "555" in reply
    assert "you" in reply.lower()
    assert "أحمد: أخي" in start()("/people")  # Names survive a restart unchanged.


def test_only_one_list_is_pinned_at_a_time(start, chat):
    say = start()
    say(f"/add {AHMED} Ahmed")
    say("/add 555 Sara")
    [pinned] = chat.pinned_texts
    assert "Ahmed" in pinned and "Sara" in pinned


@pytest.mark.parametrize("command", ["/people", f"/add {STRANGER} me", f"/remove {OWNER}"])
def test_nobody_else_can_manage_people(start, chat, command):
    say = start()
    say(f"/add {AHMED} Ahmed")
    before = chat.pinned_texts
    for user in (AHMED, STRANGER):
        assert "Ahmed" not in say(command, user=user)
    assert chat.pinned_texts == before
    say(URL, user=STRANGER)
    assert chat.videos == []


def test_owner_cannot_lock_themselves_out(start, chat):
    say = start()
    assert "always" in say(f"/remove {OWNER}")
    say(URL)
    assert len(chat.videos) == 1


def test_people_from_the_settings_can_be_named_but_not_removed_here(start, chat):
    settings = Settings.from_env(
        {"TELEGRAM_BOT_TOKEN": TOKEN, "ALLOWED_USER_IDS": f"{OWNER},{AHMED}"}
    )
    say = start(settings)
    assert str(AHMED) in say("/people")
    assert "ALLOWED_USER_IDS" in say(f"/remove {AHMED}")
    say(f"/add {AHMED} Ahmed")
    # Later taken out of the settings, the list alone keeps them in.
    start()(URL, user=AHMED)
    assert len(chat.videos) == 1


@pytest.mark.parametrize("text", ["/add", "/add Ahmed", "/add -5 x", "/add 12a", "/remove"])
def test_mistakes_are_explained(start, chat, text):
    assert text.split()[0] + " " in start()(text)
    assert chat.pinned == set()


def test_removing_an_unknown_person_says_so(start):
    assert "isn't on the list" in start()("/remove 999")


@pytest.mark.parametrize("method", ["sendMessage", "pinChatMessage"])
def test_nothing_changes_when_the_list_cannot_be_saved(start, chat, method):
    say = start()
    say("/add 555 Sara")
    chat.failing = {method}
    say(f"/add {AHMED} Ahmed")
    chat.failing = set()
    say(URL, user=AHMED)
    assert chat.videos == []
    [pinned] = chat.pinned_texts
    assert "Sara" in pinned and "Ahmed" not in pinned


def test_unreadable_list_locks_nobody_out_for_good(start, chat):
    start()(f"/add {AHMED} Ahmed")
    say = start()
    chat.failing = {"getChat"}
    say(URL, user=AHMED)
    assert "try again" in chat.last_reply  # Not "this is a private bot".
    chat.failing = set()
    say(URL, user=AHMED)
    assert len(chat.videos) == 1


def test_changes_are_refused_while_the_old_list_is_unreadable(start, chat):
    start()(f"/add {AHMED} Ahmed")
    say = start()
    chat.failing = {"getChat"}
    say("/add 555 Sara")
    chat.failing = set()
    assert "Ahmed" in say("/people")


def test_only_the_bots_own_message_counts_as_the_list(start, chat):
    chat.post(5000, OWNER, f"People with access\n\nMallory: {STRANGER}")
    chat.pinned.add(5000)
    start()(URL, user=STRANGER)
    assert chat.videos == []


def test_a_pinned_reply_is_not_mistaken_for_the_list(start, chat):
    settings = Settings.from_env(
        {"TELEGRAM_BOT_TOKEN": TOKEN, "ALLOWED_USER_IDS": f"{OWNER},{AHMED}"}
    )
    start(settings)("/people")
    chat.pinned.add(max(chat.messages))
    start()(URL, user=AHMED)  # No longer in the settings, and never added.
    assert chat.videos == []


def test_malformed_token_does_not_crash_the_client():
    client = TelegramClient("nonsense")
    assert client.bot_id is None


def test_list_survives_the_owner_pinning_something_else(start, chat):
    say = start()
    say(f"/add {AHMED} Ahmed")
    chat.post(5000, OWNER, "shopping")
    chat.pinned.add(5000)
    say.bot.handle(message(None, update_id=900, pinned_message=chat.messages[5000]))
    assert "Send me a TikTok" not in chat.last_reply
    start()(URL, user=AHMED)
    assert len(chat.videos) == 1


def pin_something_else(bot, chat):
    chat.post(5000, OWNER, "shopping")
    chat.pinned.add(5000)
    bot.handle(message(None, update_id=900, pinned_message=chat.messages[5000]))


def test_hidden_list_is_never_replaced_by_an_empty_one(start, chat):
    start()(f"/add {AHMED} Ahmed")
    say = start()
    pin_something_else(say.bot, chat)
    assert "unpin" in chat.last_reply.lower()
    assert "unpin" in say("/add 555 Sara").lower()
    assert "unpin" in say("/people").lower()

    chat.pinned.discard(5000)
    say("/add 555 Sara")
    reply = start()("/people")
    assert "Ahmed" in reply and "Sara" in reply


def test_added_person_is_not_told_to_go_away_while_the_list_is_hidden(start, chat):
    start()(f"/add {AHMED} Ahmed")
    say = start()
    pin_something_else(say.bot, chat)
    assert "try again" in say(URL, user=AHMED)


def test_notice_about_the_list_itself_is_ignored(start, chat):
    say = start()
    say(f"/add {AHMED} Ahmed")
    [list_id] = chat.pinned
    count = len(chat.messages)
    say.bot.handle(message(None, update_id=901, pinned_message=chat.messages[list_id]))
    assert chat.pinned == {list_id}
    assert len(chat.messages) == count


def test_owner_learns_about_the_commands_and_others_do_not(start):
    say = start()
    say(f"/add {AHMED} Ahmed")
    assert "/people" in say("/help")
    assert "/people" not in say("/help", user=AHMED)


def test_no_owner_without_ids():
    assert Settings.from_env({"TELEGRAM_BOT_TOKEN": TOKEN}).owner_id is None
    env = {"TELEGRAM_BOT_TOKEN": TOKEN, "ALLOWED_USER_IDS": "9, 3, 5"}
    assert Settings.from_env(env).owner_id == 9
