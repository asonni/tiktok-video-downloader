"""Tell Telegram where the bot is running. Needed once per address or token.

    python -m bot.set_webhook https://your-bot.example
"""

import argparse
import os
import sys
from getpass import getpass

from .config import Settings, SettingsError
from .telegram import TelegramClient, TelegramError


def connect(settings: Settings, telegram: TelegramClient, address: str) -> dict:
    if not address.startswith("https://"):
        raise ValueError("The address must start with https://")
    telegram.set_webhook(f"{address.rstrip('/')}/webhook", settings.webhook_secret)
    return telegram.webhook_info()


def main() -> None:
    parser = argparse.ArgumentParser(description="Connect Telegram to the deployed bot.")
    parser.add_argument("address", help="The bot's public address, such as https://my-bot.example")
    address = parser.parse_args().address
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or getpass("Bot token (hidden while typing): ")
    try:
        settings = Settings.from_env({"TELEGRAM_BOT_TOKEN": token})
        info = connect(settings, TelegramClient(settings.token), address)
    except (SettingsError, TelegramError, ValueError) as error:
        sys.exit(f"Error: {error}")
    print(f"Connected. Telegram will send messages to {info.get('url')}")


if __name__ == "__main__":
    main()
