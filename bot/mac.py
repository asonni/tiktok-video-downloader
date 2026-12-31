"""Runs the bot on a Mac, starting at login. The token is kept in the Keychain.

    python -m bot.mac install --allow 123456789                 the Mac is the bot
    python -m bot.mac install --helper-for https://bot.example  the Mac helps a hosted copy
    python -m bot.mac uninstall
"""

import argparse
import json
import logging
import os
import plistlib
import re
import subprocess
import sys
import time
from getpass import getpass
from pathlib import Path

import httpx

from .config import Settings, SettingsError
from .fallback import HelpLine, WrongTokenError, help_out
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


def login_item(python: str, project: Path, settings: dict) -> bytes:
    return plistlib.dumps(
        {
            "Label": NAME,
            "ProgramArguments": [python, "-m", "bot.mac", "run"],
            "WorkingDirectory": str(project),
            "EnvironmentVariables": settings,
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


def mac_name(run=subprocess.run) -> str:
    """Such as "Mac mini" or "MacBook Air"."""
    report = run(
        ["system_profiler", "SPHardwareDataType", "-json"], text=True, capture_output=True
    )
    try:
        return json.loads(report.stdout)["SPHardwareDataType"][0]["machine_name"]
    except (ValueError, KeyError, IndexError):
        return "Mac"


# --- Commands ----------------------------------------------------------------


def install(options: dict) -> None:
    token = getpass("Bot token (hidden while typing): ").strip()
    settings = Settings.from_env({**options, "TELEGRAM_BOT_TOKEN": token})
    helper_for = options.get("HELPER_FOR")
    if helper_for:
        check_help_line(HelpLine(helper_for, settings.handover_secret))
    name = TelegramClient(settings.token).username()
    save_token(settings.token)

    _stop()
    LOGIN_ITEM.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_ITEM.write_bytes(login_item(sys.executable, PROJECT, options))
    _start()
    if helper_for:
        print(f"Running. This Mac now helps {helper_for} with videos it can't get for @{name}.")
    else:
        print(f"Running. @{name} now answers from this Mac.")
    print(f"It starts when you log in.\nLog: {LOG}")


def check_help_line(line: HelpLine) -> None:
    if not line.address.startswith("https://"):
        raise SetupError("The address must start with https://")
    try:
        line.next(wait=0)
    except WrongTokenError:
        raise SetupError(f"{line.address} uses a different bot token") from None
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise SetupError(f"Can't reach {line.address} ({type(error).__name__})") from None


def uninstall() -> None:
    _stop()
    LOGIN_ITEM.unlink(missing_ok=True)
    subprocess.run(
        ["security", "delete-generic-password", "-a", "bot", "-s", NAME], capture_output=True
    )
    print("The bot no longer runs on this Mac, and its token is gone from the Keychain.")


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
    settings = Settings.from_env(
        {"COPY_NAME": mac_name(), **os.environ, "TELEGRAM_BOT_TOKEN": read_token()}
    )
    telegram = TelegramClient(settings.token)
    bot = Bot(settings, telegram)
    helper_for = os.environ.get("HELPER_FOR")
    if helper_for:
        help_out(bot, HelpLine(helper_for, settings.handover_secret))
    else:
        poll(bot, telegram)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Telegram bot on this Mac.")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("install", help="start the bot now and at every login")
    role = setup.add_mutually_exclusive_group(required=True)
    role.add_argument("--allow", metavar="IDS", help="be the bot, for these Telegram user IDs")
    role.add_argument("--helper-for", metavar="ADDRESS", help="help the copy of the bot at this address")
    commands.add_parser("uninstall", help="stop the bot and remove it")
    commands.add_parser("run", help="run the bot in this window")
    options = parser.parse_args()
    try:
        if options.command == "install":
            if options.helper_for:
                install({"HELPER_FOR": options.helper_for.rstrip("/")})
            else:
                install({"ALLOWED_USER_IDS": options.allow})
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
