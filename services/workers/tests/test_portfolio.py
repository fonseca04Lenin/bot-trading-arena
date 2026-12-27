from datetime import UTC, date, datetime, timedelta

from arena_workers.common.models import Bar
from arena_workers.strategies.portfolio import MAX_POSITIONS, SLIPPAGE, run_portfolio
from arena_workers.strategies.rules import Crossover, Index


def _candles(closes: list[float], start: date = date(2020, 1, 1)) -> tuple[list[Bar], list[date]]:
    days = [start + timedelta(days=i) for i in range(len(closes))]
    bars = [Bar(datetime(d.year, d.month, d.day, 21, tzinfo=UTC), c, c, c, c, 1.0) for d, c in zip(days, closes, strict=True)]
    return bars, days


def test_index_buys_once_and_tracks_the_price() -> None:
    bars, days = _candles([100.0, 110.0, 121.0])
    res = run_portfolio(Index(), {"SPY": bars}, days)
    assert [t.side for t in res.trades] == ["BUY"]
    paid = 100.0 * (1 + SLIPPAGE)
    assert abs(res.equity[-1] - 100_000 * 121.0 / paid) < 1e-6  # all cash in SPY on day one
    assert res.invested_days == 3


def test_crossover_round_trip_records_profit_and_hold_time() -> None:
    closes = [100.0] * 60 + [120.0] * 20 + [60.0] * 30  # the trend turns up, then collapses
    bars, days = _candles(closes)
    res = run_portfolio(Crossover(timeframe="1Day"), {"AAPL": bars}, days)
    sells = [t for t in res.trades if t.side == "SELL"]
    assert sells and sells[0].pnl is not None and sells[0].held_days is not None and sells[0].held_days > 0
    assert res.equity[0] == 100_000  # nothing happens until the averages have history


def test_never_holds_more_than_the_position_limit() -> None:
    closes = [100.0] * 60 + [120.0] * 20
    candles = {f"S{i}": _candles(closes)[0] for i in range(MAX_POSITIONS + 3)}
    days = _candles(closes)[1]
    res = run_portfolio(Crossover(timeframe="1Day"), candles, days)
    assert len([t for t in res.trades if t.side == "BUY"]) == MAX_POSITIONS
