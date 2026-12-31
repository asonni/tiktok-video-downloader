"""The web app that receives Telegram's messages. Runs on any Python host."""

import hmac
import logging
import os
from typing import Annotated, Optional

from fastapi import Body, Depends, FastAPI, Header, HTTPException

from .config import Settings, SettingsError
from .fallback import CHECK_IN_SECONDS, Job, OtherCopy, WaitingRoom
from .handler import Bot
from .telegram import TelegramClient

logger = logging.getLogger(__name__)


def _matches(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8", "replace"), expected.encode())


def create_app(
    settings: Optional[Settings], bot: Optional[Bot], waiting_room: Optional[WaitingRoom]
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def from_telegram(x_telegram_bot_api_secret_token: str = Header("")):
        if settings is None:
            raise HTTPException(503, "Not configured")
        if not _matches(x_telegram_bot_api_secret_token, settings.webhook_secret):
            raise HTTPException(403)

    def from_another_copy(x_handover_secret: str = Header("")):
        if settings is None:
            raise HTTPException(503, "Not configured")
        if not _matches(x_handover_secret, settings.handover_secret):
            raise HTTPException(403)

    @app.get("/")
    def home():
        return {"status": "ok" if bot else "not configured"}

    @app.post("/webhook", dependencies=[Depends(from_telegram)])
    def webhook(update: dict):
        bot.handle(update)
        return {"ok": True}

    @app.post("/handover", dependencies=[Depends(from_another_copy)])
    def handover(job: Job):
        return {"sent": bot.try_to_deliver(job)}

    @app.post("/helper/next", dependencies=[Depends(from_another_copy)])
    def next_job(wait: Annotated[int, Body(embed=True, ge=0, le=CHECK_IN_SECONDS)] = 0):
        return {"job": waiting_room.next(wait)}

    @app.post("/helper/done", dependencies=[Depends(from_another_copy)])
    def job_done(id: Annotated[str, Body()], sent: Annotated[bool, Body()]):
        waiting_room.done(id, sent)
        return {"ok": True}

    return app


def app_from_environment() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        settings = Settings.from_env(os.environ)
    except SettingsError as error:
        logger.error("Bot is not configured: %s", error)
        return create_app(None, None, None)

    waiting_room = WaitingRoom()
    helpers = [waiting_room]
    if settings.fallback_url:
        helpers.insert(0, OtherCopy(settings.fallback_url, settings.handover_secret))
    bot = Bot(settings, TelegramClient(settings.token), helpers=helpers)
    return create_app(settings, bot, waiting_room)


app = app_from_environment()
