"""Collects messages from Telegram, for running the bot without a public address."""

import logging
import time

from .telegram import TelegramError

logger = logging.getLogger(__name__)

FIRST_PAUSE = 5
LONGEST_PAUSE = 60
# Wrong token (401, 404), or another copy of the bot has taken over (409).
FINAL_CODES = (401, 404, 409)


def poll(bot, telegram, sleep=time.sleep) -> None:
    """Handle messages until Telegram gives a reason to stop."""
    connected = False
    offset = None
    pause = FIRST_PAUSE
    while True:
        try:
            if not connected:
                telegram.delete_webhook()  # Telegram delivers messages one way or the other.
                connected = True
                logger.info("Waiting for messages")
            updates = telegram.get_updates(offset)
        except TelegramError as error:
            if error.code in FINAL_CODES:
                logger.error("Stopping, because trying again won't help: %s", error)
                return
            if pause == FIRST_PAUSE:
                logger.warning("Can't reach Telegram, will keep trying: %s", error)
            sleep(pause)
            pause = min(pause * 2, LONGEST_PAUSE)
            continue

        pause = FIRST_PAUSE
        for update in updates:
            bot.handle(update)
            offset = update["update_id"] + 1  # Marks it as done with the next request.
