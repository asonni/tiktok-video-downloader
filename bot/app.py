"""The web app that receives Telegram's messages. Runs on any Python host."""

import hmac
import logging
import os
from typing import Optional

from fastapi import FastAPI, Header, HTTPException

from .config import Settings, SettingsError
from .handler import Bot
from .telegram import TelegramClient

logger = logging.getLogger(__name__)


def create_app(settings: Optional[Settings], bot: Optional[Bot]) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/")
    def home():
        return {"status": "ok" if bot else "not configured"}

    @app.post("/webhook")
    def webhook(update: dict, x_telegram_bot_api_secret_token: str = Header("")):
        if settings is None or bot is None:
            raise HTTPException(503, "Not configured")
        given = x_telegram_bot_api_secret_token.encode("utf-8", "replace")
        if not hmac.compare_digest(given, settings.webhook_secret.encode()):
            raise HTTPException(403)
        bot.handle(update)
        return {"ok": True}

    return app


def app_from_environment() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        settings = Settings.from_env(os.environ)
    except SettingsError as error:
        logger.error("Bot is not configured: %s", error)
        return create_app(None, None)
    return create_app(settings, Bot(settings, TelegramClient(settings.token)))


app = app_from_environment()
