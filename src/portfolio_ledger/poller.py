"""Background quote refresh (and, on a thread of its own, reading the card mail every 5 minutes): once at launch, then after each market's daily close.

TW closes are published after 14:30 Taipei time on weekdays; US closes after 06:00
Taipei time Tuesday–Saturday. Checking once a minute against those boundaries also
catches up after the Mac wakes from sleep. A refresh that failed is retried after 10 minutes, then 20, 40
and every hour; while the exchanges still serve yesterday's closes, every 30 minutes until midnight.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime, time, timedelta

from . import notify
from .services import recurring, tracking
from .services.ledger import Ledger, taipei_now

TW_READY = time(14, 30)
US_READY = time(6, 0)
RETRY = timedelta(minutes=10)  # after a failure, doubling up to RETRY_MAX
RETRY_MAX = timedelta(hours=1)
STALE_RETRY = timedelta(minutes=30)  # today's closes not published yet
MAIL_EVERY = 300  # seconds
log = logging.getLogger(__name__)


def last_boundary(now: datetime, at: time, weekdays: set[int]) -> datetime:
    """The most recent datetime ≤ now at time `at` on one of `weekdays` (Mon=0)."""
    day = now.date()
    for _ in range(8):
        candidate = datetime.combine(day, at, tzinfo=now.tzinfo)
        if candidate <= now and day.weekday() in weekdays:
            return candidate
        day -= timedelta(days=1)
    raise AssertionError("unreachable")


class Poller:
    def __init__(self, ledger: Ledger, on_update: Callable[[], None],
                 send: Callable[[str, str], None] = notify.send,
                 backup: Callable[[], object] = lambda: None,
                 scan_mail: Callable[[bool], bool] = lambda force: False) -> None:  # fmt: skip
        self.ledger = ledger
        self.on_update = on_update
        self.send = send
        self.backup = backup
        self.scan_mail = scan_mail  # card_inbox.scan: whether there is something new to show
        self._wake_mail = threading.Event()
        self._wake = threading.Event()
        self._force = False
        self._last_tw: datetime | None = None
        self._last_us: datetime | None = None
        self._retry: dict[str, datetime | None] = {"tw": None, "us": None}
        self._failures = {"tw": 0, "us": 0}  # in a row
        self._day: str | None = None  # recurring entries are posted once per new day

    def start(self) -> None:
        threading.Thread(target=self._run, name="poller", daemon=True).start()
        threading.Thread(target=self._run_mail, name="card-mail", daemon=True).start()  # slow mail must not hold up quotes

    def refresh_now(self) -> None:
        self._force = True
        self._wake.set()

    def scan_mail_now(self) -> None:
        self._wake_mail.set()

    def _run_mail(self) -> None:
        force = False
        while True:
            try:
                if self.scan_mail(force):
                    self.on_update()
            except Exception as e:  # the name only: its text may quote a mail
                log.error("reading card mail failed: %s", type(e).__name__)
            force = self._wake_mail.wait(MAIL_EVERY)
            self._wake_mail.clear()

    def refresh_due(self, now: datetime) -> bool:
        """Refreshes whatever is due at `now`; False when nothing is."""
        force, self._force = self._force, False
        tw_close = last_boundary(now, TW_READY, {0, 1, 2, 3, 4})

        def due(key: str, last: datetime | None, boundary: datetime) -> bool:
            retry = self._retry[key]
            return force or last is None or last < boundary or (retry is not None and now >= retry)

        tw = due("tw", self._last_tw, tw_close)
        us = due("us", self._last_us, last_boundary(now, US_READY, {1, 2, 3, 4, 5}))
        if not (tw or us):
            return False
        log.info("refreshing quotes (tw=%s us=%s)", tw, us)
        tw_ok, us_ok = self.ledger.refresh(tw=tw, us=us)
        if tw:
            self._last_tw = now
            self._plan_retry("tw", tw_ok, now)
            # On a holiday the date never comes: stop at midnight.
            if tw_ok and tw_close.date() == now.date() and self.ledger.tw_quote_date() < now.date().isoformat():
                self._retry["tw"] = now + STALE_RETRY
        if us:
            self._last_us = now
        if us or not us_ok:  # FX is fetched either way
            self._plan_retry("us", us_ok, now)
        return True

    def _plan_retry(self, key: str, ok: bool, now: datetime) -> None:
        self._failures[key] = 0 if ok else self._failures[key] + 1
        self._retry[key] = None if ok else now + min(RETRY * 2 ** min(self._failures[key] - 1, 10), RETRY_MAX)

    def new_day(self, now: datetime) -> None:
        """Once per day: back up (the launch did it for the first one), then post recurring entries."""
        today = now.date().isoformat()
        if self._day == today:
            return
        first, self._day = self._day is None, today
        if not first:
            try:
                self.backup()
            except Exception:
                log.exception("daily backup failed")
        try:
            if recurring.run_due(self.ledger):
                self.on_update()
        except Exception:  # never let the poller thread die
            log.exception("recurring entries failed")

    def _run(self) -> None:
        while True:
            now = taipei_now()
            self.new_day(now)
            if self.refresh_due(now):
                try:
                    recurring.run_due(self.ledger)  # a 定額 waiting for today's close
                except Exception:
                    log.exception("recurring entries failed")
                self.on_update()
                try:
                    tracking.notify_new(self.ledger, self.send)
                except Exception:
                    log.exception("notifications failed")
            self._wake.wait(60)
            self._wake.clear()
