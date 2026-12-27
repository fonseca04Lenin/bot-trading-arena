"""Live results with a plain answer to "is this skill or luck?": how long each bot has run, how sure we can be."""

import math
import random
from collections.abc import Sequence
from typing import Any

from arena_workers.common import metrics
from arena_workers.common.indicators import daily_returns

from . import board, db

MIN_DAYS = 20  # fewer days of equity than this and a daily t-statistic means nothing
MIN_TRIPS = 30  # fewer closed trades than this and a confidence interval is mostly noise
RESAMPLES = 1000


def t_stat(equities: Sequence[float]) -> float | None:
    """Mean daily return over its standard error. Beyond about +/-2 the result is unlikely to be luck."""
    rets = daily_returns(equities)
    if len(rets) < MIN_DAYS:
        return None
    mean = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1))
    return None if sd == 0 else mean / (sd / math.sqrt(len(rets)))


def bootstrap_mean(pnls: Sequence[float], seed: int = 7) -> tuple[float, float] | None:
    """A 95% range for the average profit per trade, from resampling the trades (fixed seed, so it is repeatable)."""
    if len(pnls) < 5:
        return None
    rng = random.Random(seed)
    n = len(pnls)
    means = sorted(sum(rng.choices(pnls, k=n)) / n for _ in range(RESAMPLES))
    return means[int(0.025 * RESAMPLES)], means[int(0.975 * RESAMPLES) - 1]


def verdict(days: int, trips: Sequence[float], interval: tuple[float, float] | None) -> str:
    if days < MIN_DAYS or len(trips) < MIN_TRIPS or interval is None:
        return "too_early"
    if interval[0] > 0:
        return "edge"
    if interval[1] < 0:
        return "losing"
    return "unproven"


def trade_stats(trips: Sequence[float]) -> dict[str, Any]:
    wins, losses = [p for p in trips if p > 0], [p for p in trips if p <= 0]
    interval = bootstrap_mean(trips)
    return {
        "trips": len(trips),
        "expectancy": sum(trips) / len(trips) if trips else None,
        "ci_low": interval[0] if interval else None,
        "ci_high": interval[1] if interval else None,
        "avg_win": sum(wins) / len(wins) if wins else None,
        "avg_loss": sum(losses) / len(losses) if losses else None,
        "profit_factor": sum(wins) / -sum(losses) if wins and losses and sum(losses) else None,
        "interval": interval,
    }


async def live_results() -> list[dict[str, Any]]:
    bots = await db.fetch("SELECT id, slug, name FROM bots ORDER BY id")
    out = []
    for b in bots:
        snaps = await db.fetch("SELECT ts, equity FROM equity_snapshots WHERE bot_id=%s ORDER BY ts", b["id"])
        closes = board.daily_closes(snaps)
        fills = await db.fetch(
            """SELECT o.symbol, o.side, f.qty, f.price FROM fills f JOIN orders o ON o.id=f.order_id
               WHERE o.bot_id=%s ORDER BY f.filled_at""", b["id"])
        trips: list[float] = []
        for sym in {r["symbol"] for r in fills}:
            trips += metrics.closed_round_trips(
                [metrics.Fill(r["side"], float(r["qty"]), float(r["price"])) for r in fills if r["symbol"] == sym])
        stats = trade_stats(trips)
        interval = stats.pop("interval")
        out.append({"slug": b["slug"], "name": b["name"], "days": len(closes),
                    "first_day": snaps[0]["ts"].isoformat() if snaps else None, "t_stat": t_stat(closes),
                    "verdict": verdict(len(closes), trips, interval), **stats})
    return out
