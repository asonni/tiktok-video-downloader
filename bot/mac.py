"""Runs the bot on a Mac, starting at login. The token is kept in the Keychain.

    python -m bot.mac install --allow 123456789
    python -m bot.mac uninstall
"""

import argparse
import logging
import os
import plistlib
import re
import subprocess
import sys
import time
from getpass import getpass
from pathlib import Path

from .config import Settings, SettingsError
from .handler import Bot
from .polling import poll
from .telegram import TelegramClient, TelegramError

NAME = "tiktok-telegram-bot"
LOGIN_ITEM = Path.home() / "Library/LaunchAgents" / f"{NAME}.plist"
LOG = Path.home() / "Library/Logs" / f"{NAME}.log"
PROJECT = Path(__file__).resolve().parent.parent


class SetupError(Exception):
    pass


# --- Token -----------------------------------------------------------------


def save_token(token: str, run=subprocess.run) -> None:
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{30,}", token):
        raise SetupError("That doesn't look like a bot token")
    # Sent as input, because other programs can see a command's arguments.
    run(
        ["security", "-i"],
        input=f'add-generic-password -U -a bot -s {NAME} -w "{token}"\n',
        text=True,
        capture_output=True,
    )
    try:
        saved = read_token(run) == token
    except SetupError:
        saved = False
    if not saved:
        raise SetupError("The Keychain didn't save the token")


def read_token(run=subprocess.run) -> str:
    result = run(
        ["security", "find-generic-password", "-a", "bot", "-s", NAME, "-w"],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise SetupError("No token in the Keychain. Run: python -m bot.mac install")
    return result.stdout.strip()


# --- Login item --------------------------------------------------------------


def login_item(python: str, project: Path, allowed_user_ids: str) -> bytes:
    return plistlib.dumps(
        {
            "Label": NAME,
            "ProgramArguments": [python, "-m", "bot.mac", "run"],
            "WorkingDirectory": str(project),
            "EnvironmentVariables": {"ALLOWED_USER_IDS": allowed_user_ids},
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ThrottleInterval": 30,
            "StandardOutPath": str(LOG),
            "StandardErrorPath": str(LOG),
        }
    )


def _launchctl(*arguments) -> bool:
    return subprocess.run(["launchctl", *arguments], capture_output=True).returncode == 0


def _stop() -> None:
    _launchctl("bootout", f"gui/{os.getuid()}/{NAME}")


def _start() -> None:
    for _ in range(10):  # A copy that was just stopped takes a moment to go away.
        if _launchctl("bootstrap", f"gui/{os.getuid()}", str(LOGIN_ITEM)):
            return
        time.sleep(1)
    raise SetupError("macOS didn't start the bot")


# --- Commands ----------------------------------------------------------------


def install(allowed_user_ids: str) -> None:
    token = getpass("Bot token (hidden while typing): ").strip()
    settings = Settings.from_env(
        {"TELEGRAM_BOT_TOKEN": token, "ALLOWED_USER_IDS": allowed_user_ids}
    )
    save_token(settings.token)
    name = TelegramClient(settings.token).username()

    _stop()
    LOGIN_ITEM.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_ITEM.write_bytes(login_item(sys.executable, PROJECT, allowed_user_ids))
    _start()
    print(f"Running. @{name} now answers from this Mac, and starts when you log in.\nLog: {LOG}")


def uninstall() -> None:
    _stop()
    LOGIN_ITEM.unlink(missing_ok=True)
    subprocess.run(
        ["security", "delete-generic-password", "-a", "bot", "-s", NAME], capture_output=True
    )
    print("The bot no longer runs on this Mac, and its token is gone from the Keychain.")


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
    settings = Settings.from_env({**os.environ, "TELEGRAM_BOT_TOKEN": read_token()})
    telegram = TelegramClient(settings.token)
    poll(Bot(settings, telegram), telegram)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Telegram bot on this Mac.")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("install", help="start the bot now and at every login")
    setup.add_argument("--allow", required=True, metavar="IDS", help="Telegram user IDs, separated by commas")
    commands.add_parser("uninstall", help="stop the bot and remove it")
    commands.add_parser("run", help="run the bot in this window")
    options = parser.parse_args()
    try:
        if options.command == "install":
            install(options.allow)
        elif options.command == "uninstall":
            uninstall()
        else:
            run()
    except (SettingsError, SetupError, TelegramError) as error:
        sys.exit(f"Error: {error}")
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
