#!/usr/bin/env python3
"""Replays the live bots over about 20 years of Yahoo Finance daily candles and writes the Results page's data.

    pip install -e "services/workers" yfinance
    python scripts/backtest_history.py            # writes apps/web/src/data/backtest.json

It runs the same strategy classes the live bots use (arena_workers.strategies), as whole portfolios, with the live
bots' settings from BOT_SEED, a 5-position limit and 2 basis points of slippage. It covers only the bots that can be
tested on daily candles. The Day Trader needs minute data, the Quant needs five-minute data and the Analyst needs the
Kronos model, so the page says they are not backtested rather than showing a number that would not be honest.
"""

import json
import math
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yfinance as yf
from arena_workers.common import db as wdb
from arena_workers.common import metrics
from arena_workers.common.models import Bar
from arena_workers.common.universe import BENCHMARK_SYMBOL, UNIVERSE
from arena_workers.strategies.portfolio import (
    STARTING_CASH,
    PortfolioResult,
    run_portfolio,
)
from arena_workers.strategies.rules import build_strategy

OUT = Path(__file__).resolve().parents[1] / "apps" / "web" / "src" / "data" / "backtest.json"
START = "2005-10-01"  # a few months before the first test day, so the 200-day average has history
FIRST_DAY = date(2006, 1, 3)
YAHOO = {s: s.replace("/", "-") for s in UNIVERSE}  # BTC/USD is BTC-USD on Yahoo
# Peak-to-trough stretches the page highlights. Each is measured the same way for every bot and for SPY.
WINDOWS = {
    "2008": ("The 2008 crash", date(2007, 10, 9), date(2009, 3, 9)),
    "2020": ("The 2020 crash", date(2020, 2, 19), date(2020, 3, 23)),
    "2022": ("The 2022 bear market", date(2022, 1, 3), date(2022, 10, 12)),
}
HINDSIGHT = {"NVDA", "BTC/USD", "ETH/USD"}  # names that look obvious only in hindsight; the variant drops them


def download() -> dict[str, list[Bar]]:
    raw = yf.download(sorted(YAHOO.values()), start=START, progress=False, auto_adjust=True, group_by="ticker")
    out: dict[str, list[Bar]] = {}
    for sym, ysym in YAHOO.items():
        df = raw[ysym].dropna(subset=["Close"])
        out[sym] = [Bar(datetime(ts.year, ts.month, ts.day, 21, tzinfo=UTC), float(r.Open), float(r.High),
                        float(r.Low), float(r.Close), float(r.Volume)) for ts, r in df.iterrows()]
    return out


def seed_params(kind: str) -> dict[str, Any]:
    return next(b["params"] for b in wdb.BOT_SEED if b["kind"] == kind)


def configs() -> list[dict[str, Any]]:
    cross, rubber = seed_params("crossover"), seed_params("rubber-band")
    return [
        {"slug": "index", "name": "The Index", "kind": "index", "params": {}, "note": "Buys SPY on day one and holds."},
        {"slug": "crossover", "name": "The Crossover", "kind": "crossover", "params": cross,
         "note": "Live settings, including the 8% stop-loss added in December 2026."},
        {"slug": "crossover-nostop", "name": "The Crossover, no stop", "kind": "crossover",
         "params": {**cross, "stop_loss": 0.0}, "note": "The same rules without the stop-loss, to show what it changes."},
        {"slug": "rubber-band", "name": "The Rubber Band", "kind": "rubber-band", "params": rubber,
         "note": "Live settings, including the 10% stop-loss added in December 2026."},
        {"slug": "rubber-band-nostop", "name": "The Rubber Band, no stop", "kind": "rubber-band",
         "params": {**rubber, "stop_loss": 0.0}, "note": "The same rules without the stop-loss."},
        {"slug": "breakout", "name": "The Breakout (daily candles)", "kind": "breakout",
         "params": {"entry": 20, "exit": 10, "timeframe": "1Day"},
         "note": "The live Breakout trades five-minute candles; this is its 20/10-day version, the only one testable here."},
    ]


def summarize(res: PortfolioResult) -> dict[str, Any]:
    eq, days = res.equity, res.days
    years = (days[-1] - days[0]).days / 365.25
    sells = [t for t in res.trades if t.side == "SELL"]
    wins = [t.pnl for t in sells if t.pnl and t.pnl > 0]
    losses = [t.pnl for t in sells if t.pnl is not None and t.pnl <= 0]
    return {
        "total_return": eq[-1] / STARTING_CASH - 1.0,
        "cagr": (eq[-1] / STARTING_CASH) ** (1 / years) - 1.0,
        "max_drawdown": metrics.max_drawdown(eq),
        "sharpe": metrics.sharpe(eq),
        "trades": len(sells),
        "win_rate": (len(wins) / len(sells)) if sells else None,
        "profit_factor": (sum(wins) / -sum(losses)) if losses and wins else None,
        "avg_hold_days": (sum(t.held_days or 0 for t in sells) / len(sells)) if sells else None,
        "invested": res.invested_days / len(days),
        "final_equity": eq[-1],
    }


def window_stats(res: PortfolioResult) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, (label, a, b) in WINDOWS.items():
        pts = [(d, e) for d, e in zip(res.days, res.equity, strict=True) if a <= d <= b]
        if len(pts) < 2:
            out[key] = None
            continue
        out[key] = {"label": label, "start": a.isoformat(), "end": b.isoformat(),
                    "return": pts[-1][1] / pts[0][1] - 1.0, "max_drawdown": metrics.max_drawdown([e for _, e in pts])}
    return out


def weekly(res: PortfolioResult) -> list[list[Any]]:
    """One point a week (the last trading day of each ISO week) keeps the file small."""
    rows: dict[tuple[int, int], tuple[date, float]] = {}
    for d, e in zip(res.days, res.equity, strict=True):
        rows[d.isocalendar()[:2]] = (d, e)
    return [[d.isoformat(), round(e, 2)] for d, e in rows.values()]


def trade_json(t: Any) -> dict[str, Any]:
    return {"day": t.day.isoformat(), "symbol": t.symbol, "side": t.side, "qty": round(t.qty, 4),
            "price": round(t.price, 2), "pnl": None if t.pnl is None else round(t.pnl, 2),
            "ret": None if t.ret is None else round(t.ret, 4), "held_days": t.held_days, "why": t.rationale}


def trade_log(res: PortfolioResult) -> dict[str, Any]:
    sells = [t for t in res.trades if t.side == "SELL"]
    ranked = sorted(sells, key=lambda t: t.pnl or 0.0)
    return {"recent": [trade_json(t) for t in res.trades[-30:][::-1]],
            "best": [trade_json(t) for t in ranked[-5:][::-1]], "worst": [trade_json(t) for t in ranked[:5]]}


def run(candles: dict[str, list[Bar]], universe: set[str]) -> dict[str, tuple[dict[str, Any], PortfolioResult]]:
    sub = {s: b for s, b in candles.items() if s in universe}
    calendar = [b.ts.date() for b in candles[BENCHMARK_SYMBOL] if b.ts.date() >= FIRST_DAY]
    out = {}
    for cfg in configs():
        strat = build_strategy(cfg["kind"], cfg["params"])
        out[cfg["slug"]] = (cfg, run_portfolio(strat, sub, calendar))
        print(f"  {cfg['slug']:20s} done", file=sys.stderr)
    return out


def stop_sweep(candles: dict[str, list[Bar]]) -> dict[str, list[dict[str, Any]]]:
    """The same two bots at a range of stop-loss levels, to show how sensitive the result is to the choice."""
    calendar = [b.ts.date() for b in candles[BENCHMARK_SYMBOL] if b.ts.date() >= FIRST_DAY]
    out: dict[str, list[dict[str, Any]]] = {}
    for kind in ("crossover", "rubber-band"):
        rows = []
        for stop in (0.0, 0.08, 0.10, 0.15, 0.20, 0.25):
            res = run_portfolio(build_strategy(kind, {**seed_params(kind), "stop_loss": stop}), candles, calendar)
            m = summarize(res)
            rows.append({"stop": stop, "total_return": m["total_return"], "max_drawdown": m["max_drawdown"],
                         "sharpe": m["sharpe"], "trades": m["trades"]})
        out[kind] = rows
    return out


def main() -> None:
    candles = download()
    print(f"downloaded {sum(len(b) for b in candles.values())} candles", file=sys.stderr)
    print("live universe", file=sys.stderr)
    main_runs = run(candles, set(UNIVERSE))
    print("without hindsight names", file=sys.stderr)
    plain_runs = run(candles, set(UNIVERSE) - HINDSIGHT)
    spy = main_runs["index"][1]
    bots = []
    for slug, (cfg, res) in main_runs.items():
        bots.append({"slug": slug, "name": cfg["name"], "note": cfg["note"], "metrics": summarize(res),
                     "windows": window_stats(res), "curve": weekly(res), "log": trade_log(res),
                     "without_hindsight": summarize(plain_runs[slug][1]), "variant_of": cfg["kind"]})
    doc = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "source": "Yahoo Finance daily candles, adjusted for splits and dividends",
        "period": {"start": spy.days[0].isoformat(), "end": spy.days[-1].isoformat()},
        "universe": list(UNIVERSE), "without_hindsight_universe": sorted(set(UNIVERSE) - HINDSIGHT),
        "assumptions": [
            "Every bot starts with $100,000 and trades the live symbols from one pot of cash.",
            "Orders fill at the day's close plus 2 basis points of slippage, at most 5 positions open at once.",
            "Each bot uses its live settings and sizes each position by the rules in its code.",
            "No commissions, taxes, margin or short selling, and the live circuit breakers are not applied.",
            "The symbols are today's survivors, and bitcoin and Ether only exist in the data from 2014 and 2017.",
        ],
        "windows": {k: {"label": v[0], "start": v[1].isoformat(), "end": v[2].isoformat()} for k, v in WINDOWS.items()},
        "not_backtested": [
            {"slug": "orb", "name": "The Day Trader", "reason": "Needs minute-by-minute candles, which free sources keep for only a few weeks."},
            {"slug": "quant", "name": "The Quant", "reason": "Trades five-minute candles against SPY; there is no long five-minute history to replay."},
            {"slug": "analyst", "name": "The Analyst", "reason": "Needs the Kronos forecasting model on five-minute candles, so only live results exist."},
        ],
        "stop_sweep": stop_sweep(candles),
        "bots": bots,
    }
    if not all(math.isfinite(b["metrics"]["total_return"]) for b in bots):
        raise SystemExit("a bot produced a non-finite return; not writing the file")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, separators=(",", ":")) + "\n")
    for b in bots:
        m = b["metrics"]
        print(f"{b['slug']:20s} return {m['total_return']:+8.1%}  cagr {m['cagr']:+6.1%}  maxdd {m['max_drawdown']:6.1%}  "
              f"sharpe {m['sharpe'] or 0:5.2f}  trades {m['trades']:5d}  win {m['win_rate'] or 0:4.0%}", file=sys.stderr)
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)", file=sys.stderr)


if __name__ == "__main__":
    main()
