import hashlib
import hmac
import re
from dataclasses import dataclass, field
from typing import Mapping


class SettingsError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    allowed_user_ids: frozenset

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise SettingsError("TELEGRAM_BOT_TOKEN is not set")

        ids = [part for part in re.split(r"[\s,]+", env.get("ALLOWED_USER_IDS", "")) if part]
        if not all(part.isdecimal() for part in ids):
            raise SettingsError("ALLOWED_USER_IDS must be numbers separated by commas")
        return cls(token, frozenset(int(part) for part in ids))

    @property
    def webhook_secret(self) -> str:
        """What Telegram must send to prove a request is genuine.

        Derived from the token, so there is no second secret to look after.
        """
        return hmac.new(self.token.encode(), b"tiktok-bot-webhook", hashlib.sha256).hexdigest()
