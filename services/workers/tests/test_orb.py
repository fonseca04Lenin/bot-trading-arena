from datetime import UTC, datetime, timedelta

from arena_workers.common.models import Bar, Position
from arena_workers.strategies.orb import OpeningRange
from arena_workers.strategies.rules import build_strategy

OPEN = datetime(2026, 1, 5, 14, 30, tzinfo=UTC)  # 09:30 ET (EST is UTC-5 in January)


def bar(i: int, o: float, h: float, l: float, c: float, start: datetime = OPEN) -> Bar:
    return Bar(start + timedelta(minutes=5 * i), o, h, l, c, 1000.0)


UP = bar(0, 100.0, 100.5, 99.8, 100.3)      # closes up
DOWN = bar(0, 100.3, 100.5, 99.8, 100.0)    # closes down


def test_buys_when_the_opening_candle_closes_up() -> None:
    sig = OpeningRange().on_bar("SPY", [UP], None)
    assert sig is not None and sig.side == "BUY" and sig.bot_slug == "orb"
    metrics = {e["metric"]: e["value"] for e in sig.evidence}
    assert metrics["OR_HIGH"] == 100.5 and metrics["OR_LOW"] == 99.8
    assert 0.01 <= sig.target_pct <= 0.10 and "stop at $99.80" in sig.rationale


def test_sells_short_when_the_opening_candle_closes_down() -> None:
    sig = OpeningRange().on_bar("SPY", [DOWN], None)
    assert sig is not None and sig.side == "SHORT" and "stop at $100.50" in sig.rationale


def test_skips_a_doji_a_tiny_range_and_a_huge_range() -> None:
    assert OpeningRange().on_bar("SPY", [bar(0, 100.0, 100.5, 99.8, 100.0)], None) is None
    assert OpeningRange().on_bar("SPY", [bar(0, 100.0, 100.03, 99.99, 100.02)], None) is None
    assert OpeningRange().on_bar("SPY", [bar(0, 100.0, 104.0, 99.0, 103.0)], None) is None


def test_a_wide_stop_gets_a_smaller_position_than_a_tight_one() -> None:
    tight = OpeningRange(risk_pct=0.0005).on_bar("SPY", [bar(0, 100.0, 100.4, 99.9, 100.3)], None)
    wide = OpeningRange(risk_pct=0.0005).on_bar("SPY", [bar(0, 100.0, 101.0, 99.6, 100.9)], None)
    assert tight is not None and wide is not None and wide.target_pct < tight.target_pct <= 0.10


def test_enters_only_on_the_opening_candle() -> None:
    assert OpeningRange().on_bar("SPY", [UP, bar(1, 100.3, 100.9, 100.2, 100.8)], None) is None


def test_long_stops_out_at_the_candle_low() -> None:
    held = Position("SPY", 10, 100.3)
    sig = OpeningRange().on_bar("SPY", [UP, bar(1, 100.3, 100.3, 99.5, 99.7)], held)
    assert sig is not None and sig.side == "SELL" and "stop" in sig.rationale
    assert OpeningRange().on_bar("SPY", [UP, bar(1, 100.3, 100.6, 100.0, 100.4)], held) is None


def test_short_stops_out_at_the_candle_high() -> None:
    held = Position("SPY", -10, 100.0)
    sig = OpeningRange().on_bar("SPY", [DOWN, bar(1, 100.0, 100.8, 100.0, 100.6)], held)
    assert sig is not None and sig.side == "COVER" and "stop" in sig.rationale
    assert OpeningRange().on_bar("SPY", [DOWN, bar(1, 100.0, 100.2, 99.9, 100.1)], held) is None


def _session_to(last_index: int) -> list[Bar]:
    return [UP] + [bar(i, 100.2, 100.3, 100.1, 100.2) for i in range(1, last_index + 1)]


def test_closes_everything_before_the_bell() -> None:
    long_pos, short_pos = Position("SPY", 10, 100.3), Position("SPY", -10, 100.0)
    # The bar at index 74 starts 15:40; 75 starts 15:45; 76 starts 15:50 and closes at 15:55.
    assert OpeningRange().on_bar("SPY", _session_to(75), long_pos) is None
    sell = OpeningRange().on_bar("SPY", _session_to(76), long_pos)
    assert sell is not None and sell.side == "SELL" and "nearly over" in sell.rationale
    cover = OpeningRange().on_bar("SPY", [DOWN] + _session_to(76)[1:], short_pos)
    assert cover is not None and cover.side == "COVER"


def test_a_position_left_over_from_yesterday_is_closed_at_the_open() -> None:
    yesterday = [bar(i, 100.2, 100.3, 100.1, 100.2) for i in range(10)]
    today = bar(0, 101.0, 101.5, 100.8, 101.2, start=OPEN + timedelta(days=1))
    sig = OpeningRange().on_bar("SPY", yesterday + [today], Position("SPY", 10, 100.0))
    assert sig is not None and sig.side == "SELL" and "from yesterday" in sig.rationale


def test_ignores_crypto_and_days_without_an_opening_candle() -> None:
    assert OpeningRange().on_bar("BTC/USD", [UP], None) is None
    late = [bar(6, 100.0, 100.5, 99.8, 100.3)]  # first bar we have starts at 10:00
    assert OpeningRange().on_bar("SPY", late, None) is None
    assert OpeningRange().on_bar("SPY", [], None) is None


def test_build_strategy_knows_the_day_trader() -> None:
    assert isinstance(build_strategy("orb", {"risk_pct": 0.002}), OpeningRange)


def test_shorts_only_skips_an_up_opening_candle_but_still_shorts_a_down_one() -> None:
    assert OpeningRange(allow_long=False).on_bar("SPY", [UP], None) is None
    sig = OpeningRange(allow_long=False).on_bar("SPY", [DOWN], None)
    assert sig is not None and sig.side == "SHORT"


def test_build_strategy_reads_allow_long() -> None:
    off, default = build_strategy("orb", {"allow_long": 0}), build_strategy("orb", {})
    assert isinstance(off, OpeningRange) and isinstance(default, OpeningRange)
    assert off.allow_long is False and default.allow_long is True


def _day_with_premarket(until_minutes: int) -> list[Bar]:
    """Thin pre-market candles from 08:00 ET (a restart's backfill adds these), then the session up to `until`."""
    pre = [bar(i, 100.0, 100.1, 99.9, 100.0, start=OPEN - timedelta(minutes=90)) for i in range(18)]
    return pre + [DOWN] + [bar(i, 100.0, 100.2, 99.9, 100.1) for i in range(1, until_minutes // 5 + 1)]


def test_pre_market_candles_do_not_stop_it_closing_before_the_bell() -> None:
    held = Position("SPY", -10, 100.0)
    bars = _day_with_premarket(6 * 60 + 20)  # the 15:50 candle
    sig = OpeningRange().on_bar("SPY", bars, held)
    assert sig is not None and sig.side == "COVER" and "nearly over" in sig.rationale


def test_pre_market_candles_do_not_hide_the_opening_candle_either() -> None:
    pre = [bar(i, 100.0, 100.1, 99.9, 100.0, start=OPEN - timedelta(minutes=90)) for i in range(18)]
    sig = OpeningRange().on_bar("SPY", pre + [DOWN], None)
    assert sig is not None and sig.side == "SHORT" and "stop at $100.50" in sig.rationale


def test_after_hours_candles_are_ignored_too() -> None:
    held = Position("SPY", -10, 100.0)
    close = OPEN + timedelta(hours=6, minutes=30)  # 16:00 ET
    after = [bar(i, 100.0, 100.1, 99.9, 100.0, start=close) for i in range(3)]
    # The last candle is an after-hours one: there is nothing to decide on, so it must not act on it.
    assert OpeningRange().on_bar("SPY", _day_with_premarket(6 * 60 + 15) + after, held) is None


def test_the_live_day_trader_sizes_bigger_than_the_old_ten_percent_cap() -> None:
    from arena_workers.common.db import BOT_SEED

    params = next(b["params"] for b in BOT_SEED if b["slug"] == "orb")
    assert params["max_position_pct"] == 0.20 and params["max_short_book"] == 1.0
    live = build_strategy("orb", params)
    old = build_strategy("orb", {"risk_pct": 0.001, "allow_long": False})
    assert isinstance(live, OpeningRange) and live.max_pct == 0.20 and old.max_pct == 0.10  # type: ignore[union-attr]
    wide = bar(0, 100.0, 100.8, 99.8, 99.9)  # a stop 0.9% above the entry
    big, small = live.on_bar("SPY", [wide], None), old.on_bar("SPY", [wide], None)
    assert big is not None and small is not None and big.side == small.side == "SHORT"
    assert small.target_pct == 0.10 and big.target_pct == 0.20  # both hit their caps; the new one is twice as big
    narrow = bar(0, 100.0, 100.1, 99.5, 99.9)  # a stop 0.2% above the entry
    assert live.on_bar("SPY", [narrow], None).target_pct == 0.20  # type: ignore[union-attr]
    # The opening-range filter (at most 1.5% wide) keeps every stop under about 1.5%, and 0.3% of equity risked over a
    # 1.5% stop is 20% of equity, so every trade now sizes at the cap: a flat 20% of equity per short.
    widest = bar(0, 100.0, 101.3, 99.8, 99.9)  # a stop 1.4% above the entry
    sized = live.on_bar("SPY", [widest], None)
    assert sized is not None and sized.target_pct == 0.20
