"""Base class for all bookmaker scrapers.

Bakes in the data-freshness circuit breaker from the hardening addendum:
a scraper that starts returning stale data should stop feeding the engine
rather than let it generate false-positive arbs.
"""

import asyncio
import time
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone

# A refresh request (see raw_publisher.listen_for_refresh_requests) can
# start a cycle early, but never sooner than this after the previous cycle
# started -- however many arbs ask, a bookmaker is read at most this often.
MIN_SECONDS_BETWEEN_CYCLES = 15.0


def seconds_until_next_tick(interval_seconds: float, now: float | None = None) -> float:
    """Seconds from now to the next wall-clock multiple of interval_seconds."""
    if interval_seconds <= 0:
        return 0.0
    now = time.time() if now is None else now
    return interval_seconds - (now % interval_seconds)


class StaleDataError(Exception):
    """Raised when scraped data is older than the freshness threshold."""


class BaseScraper(ABC):
    bookmaker_id: str
    max_staleness: timedelta = timedelta(seconds=5)

    @abstractmethod
    async def fetch_raw_odds(self) -> dict:
        """Fetch the raw odds payload from the bookmaker. Implemented per-adapter."""

    @abstractmethod
    def to_odds_events(self, raw: dict) -> list:
        """Map the bookmaker's raw payload onto a list of the universal OddsEvent
        schema (see scanner-schemas). A list because bookmaker feeds are bulk
        endpoints returning many events/markets/odds in one response, not one
        event per call. Implemented per-adapter."""

    def request_refresh(self) -> None:
        """Ends the current wait between poll cycles early, so the next
        cycle starts now (subject to MIN_SECONDS_BETWEEN_CYCLES)."""
        self._refresh_event().set()

    async def wait_for_next_cycle(self, interval_seconds: float) -> None:
        """What each scraper's poll() awaits between cycles instead of a
        plain asyncio.sleep: until the next multiple of interval_seconds on
        the wall clock, unless request_refresh() cuts it short.

        Aligning to the wall clock (every container's clock is NTP-synced)
        makes every bookmaker's cycle start at the same instants -- :00,
        :45, :30 ... -- so the two legs of an arb are read seconds apart
        instead of anywhere up to a whole interval apart. In the 17-day
        dataset that gap was a median 33 s, and the wider it was the more
        likely the "arb" was a stale price, not a real one."""
        event = self._refresh_event()
        timeout = seconds_until_next_tick(interval_seconds)
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass
        else:
            last = getattr(self, "_cycle_started_at", None)
            if last is not None:
                remaining = MIN_SECONDS_BETWEEN_CYCLES - (time.monotonic() - last)
                if remaining > 0:
                    await asyncio.sleep(remaining)
        event.clear()
        self._cycle_started_at = time.monotonic()

    def _refresh_event(self) -> asyncio.Event:
        # Created lazily: subclasses don't call a base __init__, and the
        # Event must belong to the running loop.
        event = getattr(self, "_refresh", None)
        if event is None:
            event = self._refresh = asyncio.Event()
        return event

    def check_freshness(self, scraped_at: datetime) -> None:
        age = datetime.now(timezone.utc) - scraped_at
        if age > self.max_staleness:
            raise StaleDataError(
                f"{self.bookmaker_id}: odds are {age.total_seconds():.1f}s old, "
                f"exceeds max_staleness of {self.max_staleness.total_seconds()}s"
            )
