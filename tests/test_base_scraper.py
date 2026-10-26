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
async def test_wait_for_next_cycle_without_a_request_ends_on_the_next_tick():
    import time

    scraper = _FakeScraper()
    start = time.time()
    await scraper.wait_for_next_cycle(0.5)
    end = time.time()
    assert end - start <= 0.55
    assert min(end % 0.5, 0.5 - end % 0.5) < 0.05  # landed on a 0.5 s boundary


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


def test_cycles_align_to_wall_clock_multiples_of_the_interval():
    from ingestion.base_scraper import seconds_until_next_tick

    tick = 45 * 22_222_222  # a wall-clock multiple of 45 s
    assert seconds_until_next_tick(45, now=tick + 35.0) == pytest.approx(10.0)
    assert seconds_until_next_tick(45, now=tick + 35.5) == pytest.approx(9.5)
    # Two scrapers whose previous cycles ended at different moments both
    # land on the same next tick.
    a = tick + 20.0 + seconds_until_next_tick(45, now=tick + 20.0)
    b = tick + 41.0 + seconds_until_next_tick(45, now=tick + 41.0)
    assert a == b
    assert seconds_until_next_tick(0) == 0.0
