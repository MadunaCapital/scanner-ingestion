from datetime import datetime, timedelta, timezone

import pytest

from ingestion.base_scraper import BaseScraper, StaleDataError


class _FakeScraper(BaseScraper):
    bookmaker_id = "fake_bookie"

    async def fetch_raw_odds(self) -> dict:
        return {}

    def to_odds_events(self, raw: dict) -> list:
        return []


def test_check_freshness_passes_for_recent_data():
    scraper = _FakeScraper()
    scraper.check_freshness(datetime.now(timezone.utc))  # should not raise


def test_check_freshness_raises_for_stale_data():
    scraper = _FakeScraper()
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=30)

    with pytest.raises(StaleDataError):
        scraper.check_freshness(stale_time)


def test_check_freshness_respects_custom_threshold():
    scraper = _FakeScraper()
    scraper.max_staleness = timedelta(seconds=60)
    borderline_time = datetime.now(timezone.utc) - timedelta(seconds=30)

    scraper.check_freshness(borderline_time)  # should not raise, within custom threshold


@pytest.mark.asyncio
async def test_wait_for_next_cycle_waits_the_full_interval_without_a_request():
    import time

    scraper = _FakeScraper()
    start = time.monotonic()
    await scraper.wait_for_next_cycle(0.2)
    assert time.monotonic() - start >= 0.19


@pytest.mark.asyncio
async def test_request_refresh_ends_the_wait_early():
    import asyncio
    import time

    import ingestion.base_scraper as base

    scraper = _FakeScraper()
    base_gap, base.MIN_SECONDS_BETWEEN_CYCLES = base.MIN_SECONDS_BETWEEN_CYCLES, 0.0
    try:
        start = time.monotonic()
        asyncio.get_running_loop().call_later(0.05, scraper.request_refresh)
        await scraper.wait_for_next_cycle(10)
        assert time.monotonic() - start < 1
    finally:
        base.MIN_SECONDS_BETWEEN_CYCLES = base_gap


@pytest.mark.asyncio
async def test_an_early_cycle_still_respects_the_minimum_gap_between_cycles():
    import asyncio
    import time

    import ingestion.base_scraper as base

    scraper = _FakeScraper()
    base_gap, base.MIN_SECONDS_BETWEEN_CYCLES = base.MIN_SECONDS_BETWEEN_CYCLES, 0.3
    try:
        await scraper.wait_for_next_cycle(0)  # marks a cycle as just started
        start = time.monotonic()
        scraper.request_refresh()
        await scraper.wait_for_next_cycle(10)
        assert 0.25 <= time.monotonic() - start < 1
    finally:
        base.MIN_SECONDS_BETWEEN_CYCLES = base_gap
