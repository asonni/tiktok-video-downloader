"""Who may use the bot, managed by its owner from Telegram.

The list lives in a pinned message in the owner's chat with the bot, because free
hosting keeps no files. People in ALLOWED_USER_IDS always have access as well.
"""

import logging
import re
from threading import Lock
from typing import Dict, Optional

from .config import Settings
from .telegram import TelegramClient, TelegramError

logger = logging.getLogger(__name__)

TITLE = "People with access"
FOOTER = "This is the bot's list. Please keep it pinned."
LONGEST_NAME = 40

ADD_USAGE = "Send /add with the person's Telegram ID and a name, like this:\n/add 123456789 Ahmed"
REMOVE_USAGE = "Send /remove with the person's name or Telegram ID, like this:\n/remove Ahmed"
HIDDEN = (
    "I keep the list of people in a pinned message here, and can't read it while another message "
    "is pinned on top. Please unpin that message, then try again."
)
NOT_SAVED = "I couldn't save that, so nothing changed. Please try again."


class ListHiddenError(Exception):
    """Something else is pinned on top. The list may exist, so don't treat it as empty."""


class People:
    def __init__(self, settings: Settings, telegram: TelegramClient):
        self._owner = settings.owner_id
        self._permanent = settings.allowed_user_ids
        self._telegram = telegram
        self._lock = Lock()
        self._names: Optional[Dict[int, str]] = None  # Not read from Telegram yet.
        self._message_id: Optional[int] = None

    def is_owner(self, user_id: int) -> bool:
        return self._owner is not None and user_id == self._owner

    def may_use_bot(self, user_id: int) -> bool:
        """Raises an error when the list can't be read, which isn't a "no"."""
        if user_id in self._permanent:
            return True
        with self._lock:
            return user_id in self._load()

    def command(self, text: str) -> Optional[str]:
        """Carry out the owner's command and return the reply, or None if it isn't one."""
        command, _, rest = text.strip().partition(" ")
        action = {"/people": self._show, "/add": self._add, "/remove": self._remove}.get(
            command.split("@")[0].lower()
        )
        if action is None:
            return None
        with self._lock:
            try:
                return action(rest.strip())
            except ListHiddenError:
                return HIDDEN
            except TelegramError as error:
                logger.error("List of people: %s", error)
                return NOT_SAVED

    def message_was_pinned(self, message: dict) -> Optional[str]:
        """Bots only see the newest pinned message, so put the list back on top.

        Returns what to tell the owner, if anything.
        """
        if self._is_our_list(message):
            return None
        with self._lock:
            try:
                if self._names is None:
                    self._load()
                elif self._names:
                    self._save(self._names)
            except ListHiddenError:
                return HIDDEN
            except TelegramError as error:
                logger.error("List of people: %s", error)
        return None

    # --- Commands ------------------------------------------------------------

    def _show(self, _: str) -> str:
        names = self._load()
        lines = [f"You (the owner): {self._owner}"]
        lines += [f"{name}: {user_id}" for user_id, name in names.items()]
        others = self._permanent - {self._owner} - names.keys()
        lines += [f"From ALLOWED_USER_IDS: {user_id}" for user_id in sorted(others)]
        return "\n".join([TITLE, "", *lines])

    def _add(self, rest: str) -> str:
        number, _, name = rest.partition(" ")
        if not number.isdecimal():
            return ADD_USAGE
        user_id = int(number)
        if self.is_owner(user_id):
            return "That's you. You always have access."
        name = " ".join(name.split())[:LONGEST_NAME] or "No name"
        self._save({**self._load(), user_id: name})
        return f"{name} ({user_id}) can use the bot now."

    def _remove(self, rest: str) -> str:
        if not rest:
            return REMOVE_USAGE
        if rest.isdecimal() and self.is_owner(int(rest)):
            return "That's you. You always have access."

        names = self._load()
        matches = [i for i, name in names.items() if rest == str(i) or rest.casefold() == name.casefold()]
        if len(matches) > 1:
            return "More than one person has that name. Send /remove with the ID instead."
        user_id = matches[0] if matches else int(rest) if rest.isdecimal() else None
        name = names.get(user_id)
        if matches:
            self._save({i: n for i, n in names.items() if i != user_id})
        if user_id in self._permanent:
            return (
                f"{name or user_id} still has access, because their ID is in the hosting "
                "setting ALLOWED_USER_IDS. Take it out there as well."
            )
        if not matches:
            return f"{rest} isn't on the list. Send /people to see it."
        return f"{name} ({user_id}) can't use the bot any more."

    # --- The pinned message ----------------------------------------------------

    def _load(self) -> Dict[int, str]:
        if self._names is None:
            pinned = self._telegram.pinned_message(self._owner) if self._owner else None
            if pinned and not self._is_our_list(pinned):
                raise ListHiddenError()
            self._names = {}
            if pinned:
                self._message_id = pinned["message_id"]
                found = re.findall(r"^(.+): (\d+)$", pinned["text"], re.MULTILINE)
                self._names = {int(user_id): name for name, user_id in found}
        return self._names

    def _is_our_list(self, message: dict) -> bool:
        sender = (message.get("from") or {}).get("id")
        text = message.get("text", "")
        by_this_bot = sender is not None and sender == self._telegram.bot_id
        return by_this_bot and text.startswith(TITLE) and text.endswith(FOOTER)

    def _save(self, names: Dict[int, str]) -> None:
        lines = [f"{name}: {user_id}" for user_id, name in names.items()] or ["Nobody yet"]
        text = "\n".join([TITLE, "", *lines, "", FOOTER])
        new_message = self._telegram.pin_new_message(self._owner, text)
        old_message, self._message_id, self._names = self._message_id, new_message, names
        if old_message:
            try:
                self._telegram.remove_message(self._owner, old_message)
            except TelegramError as error:
                logger.warning("Old list not removed: %s", error)
