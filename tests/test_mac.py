import plistlib
from subprocess import CompletedProcess

import httpx
import pytest

from bot import mac
from bot.fallback import HelpLine

TOKEN = "123456:test_token-abcdefghijklmnopqrstuvwxyz"


class FakeKeychain:
    """Understands the two forms of the security command that we use."""

    def __init__(self, broken=False):
        self.saved = None
        self.broken = broken
        self.commands = []

    def __call__(self, command, input=None, **options):
        self.commands.append(command)
        if command == ["security", "-i"] and not self.broken:
            self.saved = input.split('-w "')[1].split('"')[0]
        found = "find-generic-password" in command and self.saved
        return CompletedProcess(command, 0 if found else 44, stdout=f"{self.saved}\n" if found else "")


def test_token_is_kept_in_the_keychain():
    keychain = FakeKeychain()
    mac.save_token(TOKEN, keychain)
    assert mac.read_token(keychain) == TOKEN


def test_token_never_appears_in_a_command_line():
    # Any program on the Mac can read another program's command line.
    keychain = FakeKeychain()
    mac.save_token(TOKEN, keychain)
    assert TOKEN not in str(keychain.commands)


@pytest.mark.parametrize("token", ["", "hello", 'x" ; delete-keychain "', f"{TOKEN}\nmore"])
def test_refuses_anything_that_is_not_a_token(token):
    keychain = FakeKeychain()
    with pytest.raises(mac.SetupError):
        mac.save_token(token, keychain)
    assert keychain.commands == []


def test_notices_when_the_keychain_did_not_save():
    with pytest.raises(mac.SetupError, match="Keychain"):
        mac.save_token(TOKEN, FakeKeychain(broken=True))


def test_missing_token_is_explained():
    with pytest.raises(mac.SetupError, match="install"):
        mac.read_token(FakeKeychain())


def test_login_item_starts_the_bot_and_holds_no_secret(tmp_path):
    item = plistlib.loads(mac.login_item("/project/.venv/bin/python", tmp_path, {"ALLOWED_USER_IDS": "42,43"}))
    assert item["ProgramArguments"] == ["/project/.venv/bin/python", "-m", "bot.mac", "run"]
    assert item["WorkingDirectory"] == str(tmp_path)
    assert item["EnvironmentVariables"] == {"ALLOWED_USER_IDS": "42,43"}
    assert item["RunAtLoad"] is True
    # Restart after a crash, but not after the bot decides to stop.
    assert item["KeepAlive"] == {"SuccessfulExit": False}


def test_helper_setup_refuses_an_unprotected_address():
    with pytest.raises(mac.SetupError, match="https"):
        mac.check_help_line(HelpLine("http://bot.example", "secret"))


@pytest.mark.parametrize(
    ("answer", "problem"),
    [(httpx.Response(403), "different bot token"), (httpx.Response(404), "Can't reach")],
)
def test_helper_setup_explains_connection_problems(answer, problem):
    client = httpx.Client(transport=httpx.MockTransport(lambda request: answer))
    with pytest.raises(mac.SetupError, match=problem):
        mac.check_help_line(HelpLine("https://bot.example", "secret", client))


def test_mac_knows_what_it_is():
    report = '{"SPHardwareDataType": [{"machine_name": "Mac mini"}]}'
    assert mac.mac_name(lambda *a, **k: CompletedProcess(a, 0, stdout=report)) == "Mac mini"


@pytest.mark.parametrize("output", ["", "not json", "{}", '{"SPHardwareDataType": []}'])
def test_unknown_mac_is_just_called_mac(output):
    assert mac.mac_name(lambda *a, **k: CompletedProcess(a, 0, stdout=output)) == "Mac"
