"""Lets one copy of the bot pass a failed video on to another.

Telegram delivers messages to a single copy, but every copy can send videos. So
the copy that receives a link asks the others for help when it can't download it:

- OtherCopy asks a hosted copy, which has an address of its own.
- WaitingRoom keeps the job until a Mac, which has no address, comes to collect it.
"""

import logging
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from threading import Condition, Event
from time import monotonic
from typing import Optional
from uuid import uuid4

import httpx

from downloader.utils import is_facebook_url

logger = logging.getLogger(__name__)

SECRET_HEADER = "X-Handover-Secret"
WAKE_SECONDS = 90  # A sleeping copy needs about a minute.
WAKE_PAUSE = 5
WORK_SECONDS = 240  # To download a video and send it.
CHECK_IN_SECONDS = 25  # How long the Mac's request is held open.
GONE_AFTER_SECONDS = 40  # Counted from the start of that request.
FIRST_PAUSE = 5
LONGEST_PAUSE = 60


@dataclass(frozen=True)
class Job:
    url: str
    chat_id: int
    message_id: Optional[int] = None


class WrongTokenError(Exception):
    """The other copy uses a different bot token."""


# --- Asking a hosted copy ------------------------------------------------------


class OtherCopy:
    def __init__(self, address, secret, client=None, sleep=time.sleep, clock=monotonic):
        self._address = address
        self._headers = {SECRET_HEADER: secret}
        self._client = client or httpx.Client(timeout=httpx.Timeout(WORK_SECONDS, connect=10))
        self._sleep = sleep
        self._clock = clock

    def deliver(self, job: Job) -> bool:
        """Ask the other copy to send the video. True if it did."""
        if is_facebook_url(job.url):
            # Facebook refuses for lack of a login, not because of the country, so
            # waking another hosted copy would only cost time and free hours.
            return False
        logger.info("Asking %s", self._address)
        give_up_at = self._clock() + WAKE_SECONDS
        while True:
            try:
                response = self._client.post(
                    f"{self._address}/handover", json=asdict(job), headers=self._headers
                )
                if response.status_code in (403, 404):
                    logger.error("%s refused: HTTP %s", self._address, response.status_code)
                    return False
                answer = response.json()
                if isinstance(answer, dict) and "sent" in answer:
                    return answer["sent"] is True
            except httpx.ReadTimeout:
                logger.warning("%s took too long", self._address)
                return False  # It may still be busy, so don't ask twice.
            except (httpx.HTTPError, ValueError):
                pass  # Still waking up.
            if self._clock() >= give_up_at:
                logger.warning("%s didn't wake up", self._address)
                return False
            self._sleep(WAKE_PAUSE)


# --- Waiting for a Mac to collect the job --------------------------------------


@dataclass
class _Ticket:
    job: Job
    id: str = field(default_factory=lambda: uuid4().hex)
    finished: Event = field(default_factory=Event)
    sent: bool = False


class WaitingRoom:
    def __init__(self, clock=monotonic):
        self._clock = clock
        self._changed = Condition()
        self._waiting = deque()
        self._taken = {}
        self._last_seen = None

    def deliver(self, job: Job, timeout: float = WORK_SECONDS) -> bool:
        """Wait for the Mac to send the video. True if it did."""
        ticket = _Ticket(job)
        with self._changed:
            if not self._mac_is_connected():
                logger.info("No Mac is connected to help")
                return False
            logger.info("Asking the Mac")
            self._waiting.append(ticket)
            self._changed.notify()
        ticket.finished.wait(timeout)
        with self._changed:
            if ticket in self._waiting:
                self._waiting.remove(ticket)
            self._taken.pop(ticket.id, None)
        return ticket.sent

    def next(self, wait: float) -> Optional[dict]:
        """Called by the Mac to collect a job, waiting for one if there is none."""
        with self._changed:
            self._last_seen = self._clock()
            self._changed.wait_for(lambda: self._waiting, timeout=wait)
            if not self._waiting:
                return None
            ticket = self._waiting.popleft()
            self._taken[ticket.id] = ticket
            return {"id": ticket.id, **asdict(ticket.job)}

    def done(self, job_id: str, sent: bool) -> None:
        with self._changed:
            ticket = self._taken.pop(job_id, None)
            self._last_seen = self._clock()
        if ticket:
            ticket.sent = sent
            ticket.finished.set()

    def _mac_is_connected(self) -> bool:
        if self._taken:
            return True  # Busy with another video.
        return self._last_seen is not None and self._clock() - self._last_seen < GONE_AFTER_SECONDS


# --- The Mac's side ------------------------------------------------------------


class HelpLine:
    """The Mac's connection to the copy it helps."""

    def __init__(self, address, secret, client=None):
        self.address = address
        self._headers = {SECRET_HEADER: secret}
        self._client = client or httpx.Client(timeout=httpx.Timeout(60, connect=10))

    def next(self, wait: int = CHECK_IN_SECONDS) -> Optional[dict]:
        return self._post("next", {"wait": wait})["job"]

    def done(self, job_id: str, sent: bool) -> None:
        self._post("done", {"id": job_id, "sent": sent})

    def _post(self, action: str, body: dict) -> dict:
        response = self._client.post(
            f"{self.address}/helper/{action}", json=body, headers=self._headers
        )
        if response.status_code == 403:
            raise WrongTokenError()
        response.raise_for_status()
        return response.json()


def help_out(bot, line, sleep=time.sleep) -> None:
    """Collect jobs and send the videos until the token stops matching."""
    connected = False
    pause = FIRST_PAUSE
    while True:
        try:
            job = line.next()
            if not connected:
                logger.info("Connected, ready to help %s", line.address)
                connected = True
            pause = FIRST_PAUSE
            if job:
                job_id = job.pop("id")
                line.done(job_id, bot.try_to_deliver(Job(**job)))
        except WrongTokenError:
            logger.error("Stopping, because %s uses a different bot token", line.address)
            return
        except (httpx.HTTPError, ValueError, KeyError) as error:
            if pause == FIRST_PAUSE:
                logger.warning(
                    "Can't reach %s, will keep trying (%s)", line.address, type(error).__name__
                )
            connected = False
            sleep(pause)
            pause = min(pause * 2, LONGEST_PAUSE)
