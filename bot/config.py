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
    fallback_url: str = ""  # Another copy to ask when this one can't get a video.
    copy_name: str = ""  # Shown under each video this copy sends.

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise SettingsError("TELEGRAM_BOT_TOKEN is not set")

        ids = [part for part in re.split(r"[\s,]+", env.get("ALLOWED_USER_IDS", "")) if part]
        if not all(part.isdecimal() for part in ids):
            raise SettingsError("ALLOWED_USER_IDS must be numbers separated by commas")

        fallback_url = env.get("FALLBACK_URL", "").strip().rstrip("/")
        if fallback_url and not fallback_url.startswith("https://"):
            raise SettingsError("FALLBACK_URL must start with https://")
        copy_name = env.get("COPY_NAME", "").strip()
        return cls(token, frozenset(int(part) for part in ids), fallback_url, copy_name)

    @property
    def webhook_secret(self) -> str:
        """What Telegram must send to prove a request is genuine.

        Derived from the token, so there is no second secret to look after.
        """
        return self._derive(b"tiktok-bot-webhook")

    @property
    def handover_secret(self) -> str:
        """What copies of the bot send each other. They all share the token."""
        return self._derive(b"tiktok-bot-handover")

    def _derive(self, purpose: bytes) -> str:
        return hmac.new(self.token.encode(), purpose, hashlib.sha256).hexdigest()
