import json
import logging
from pathlib import Path
from typing import Optional

import httpx

from downloader.scraper import VideoInfo

# Bot API addresses contain the token, and httpx logs every address it requests.
logging.getLogger("httpx").setLevel(logging.WARNING)


class TelegramError(Exception):
    """A failed Bot API call. Never contains the address, which holds the token."""

    def __init__(self, message: str, code: Optional[int] = None):
        super().__init__(message)
        self.code = code


class TelegramTimeout(TelegramError):
    """Telegram got the request but didn't confirm it in time. It may still act on it."""


class TelegramClient:
    def __init__(self, token: str, client: Optional[httpx.Client] = None):
        self._base = f"https://api.telegram.org/bot{token}"
        bot_id = token.split(":")[0]
        self.bot_id = int(bot_id) if bot_id.isdecimal() else None
        self._client = client or httpx.Client(timeout=httpx.Timeout(60, connect=10))

    def send_message(self, chat_id: int, text: str, reply_to: Optional[int] = None) -> None:
        payload = {"chat_id": chat_id, "text": text}
        if reply_to:
            payload["reply_parameters"] = _reply(reply_to)
        self._call("sendMessage", json=payload)

    def send_uploading(self, chat_id: int) -> None:
        """Show "sending a video..." in the chat for the next five seconds."""
        self._call("sendChatAction", json={"chat_id": chat_id, "action": "upload_video"})

    def send_video(
        self, chat_id: int, path: Path, info: VideoInfo, caption: str, reply_to: Optional[int] = None
    ) -> None:
        fields = {"chat_id": str(chat_id), "caption": caption, "supports_streaming": "true"}
        for name in ("duration", "width", "height"):
            if getattr(info, name):
                fields[name] = str(getattr(info, name))
        if reply_to:
            fields["reply_parameters"] = json.dumps(_reply(reply_to))
        with open(path, "rb") as file:
            video = (f"tiktok_{info.video_id}.mp4", file, "video/mp4")
            self._call("sendVideo", data=fields, files={"video": video})

    def pinned_message(self, chat_id: int) -> Optional[dict]:
        """The newest pinned message in the chat."""
        return self._call("getChat", json={"chat_id": chat_id}).get("pinned_message")

    def pin_new_message(self, chat_id: int, text: str) -> int:
        sent = self._call("sendMessage", json={"chat_id": chat_id, "text": text})["message_id"]
        try:
            self._call(
                "pinChatMessage",
                json={"chat_id": chat_id, "message_id": sent, "disable_notification": True},
            )
        except TelegramError:
            self.remove_message(chat_id, sent)
            raise
        return sent

    def remove_message(self, chat_id: int, message_id: int) -> None:
        message = {"chat_id": chat_id, "message_id": message_id}
        try:
            self._call("deleteMessage", json=message)
        except TelegramError:  # Telegram only deletes messages from the last two days.
            self._call("unpinChatMessage", json=message)

    def set_webhook(self, url: str, secret: str) -> None:
        self._call(
            "setWebhook",
            json={
                "url": url,
                "secret_token": secret,
                "allowed_updates": ["message"],
                "max_connections": 5,
                "drop_pending_updates": True,
            },
        )

    def webhook_info(self) -> dict:
        return self._call("getWebhookInfo", json={})

    def delete_webhook(self) -> None:
        self._call("deleteWebhook", json={"drop_pending_updates": False})

    def get_updates(self, offset: Optional[int]) -> list:
        """Wait up to 50 seconds for new messages."""
        payload = {"timeout": 50, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        return self._call("getUpdates", json=payload)

    def username(self) -> str:
        return self._call("getMe", json={})["username"]

    def _call(self, method: str, **request):
        try:
            reply = self._client.post(f"{self._base}/{method}", **request).json()
        except httpx.ReadTimeout:
            raise TelegramTimeout(f"{method}: no confirmation in time") from None
        except (httpx.HTTPError, ValueError) as error:
            raise TelegramError(f"{method}: {type(error).__name__}") from None
        if not reply.get("ok"):
            raise TelegramError(
                f"{method}: {reply.get('description', 'unknown error')}", reply.get("error_code")
            )
        return reply.get("result")


def _reply(message_id: int) -> dict:
    return {"message_id": message_id, "allow_sending_without_reply": True}
