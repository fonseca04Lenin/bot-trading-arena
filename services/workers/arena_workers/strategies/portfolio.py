"""Replay a rule bot over years of daily candles as a whole portfolio, under the live caps and costs.

`backtest.run_backtest` tests one symbol at a time. The live bots trade a basket from one pot of cash, so this runs
the same strategy classes across every symbol together: at most `MAX_POSITIONS` open at once, each order sized by
the strategy's own target share of equity (and never more than the cash on hand), filled at the day's close plus
`SLIPPAGE`. It is pure: candles in, equity curve and trade list out.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from ..common.models import Bar, Position
from .base import Strategy
from .rules import LOOKBACK_BARS

SLIPPAGE = 0.0002  # the same 2 basis points the live simulator charges
MAX_POSITIONS = 5  # the execution service's limit on open positions per bot
STARTING_CASH = 100_000.0


@dataclass(frozen=True, slots=True)
class PortfolioTrade:
    day: date
    symbol: str
    side: str  # BUY or SELL
    qty: float
    price: float
    pnl: float | None  # dollars, on a SELL
    ret: float | None  # fraction of cost, on a SELL
    held_days: int | None
    rationale: str


@dataclass(frozen=True, slots=True)
class PortfolioResult:
    days: list[date]
    equity: list[float]
    trades: list[PortfolioTrade]
    invested_days: int  # days with at least one open position


def run_portfolio(strategy: Strategy, candles: Mapping[str, Sequence[Bar]], calendar: Sequence[date],
                  starting_cash: float = STARTING_CASH) -> PortfolioResult:
    """`candles` maps symbol to its daily bars, oldest first; `calendar` is the days to step through."""
    want: int = getattr(strategy, "history_bars", LOOKBACK_BARS)
    index = {sym: {b.ts.date(): i for i, b in enumerate(bars)} for sym, bars in candles.items()}
    cash = starting_cash
    held: dict[str, Position] = {}
    opened: dict[str, date] = {}
    last: dict[str, float] = {}
    days: list[date] = []
    equity: list[float] = []
    trades: list[PortfolioTrade] = []
    invested = 0
    for day in calendar:
        windows: dict[str, Sequence[Bar]] = {}
        for sym, bars in candles.items():
            i = index[sym].get(day)
            if i is not None:
                windows[sym] = bars[max(0, i + 1 - want): i + 1]
                last[sym] = bars[i].c
        marked = cash + sum(p.qty * last.get(s, p.avg_cost) for s, p in held.items())
        for sym, window in windows.items():
            sig = strategy.on_bar(sym, window, held.get(sym))
            if sig is None:
                continue
            close = window[-1].c
            if sig.side == "BUY" and sym not in held and len(held) < MAX_POSITIONS:
                px = close * (1 + SLIPPAGE)
                spend = min(marked * sig.target_pct, cash)
                if spend <= 0:
                    continue
                qty = spend / px
                cash -= spend
                held[sym] = Position(sym, qty, px)
                opened[sym] = day
                trades.append(PortfolioTrade(day, sym, "BUY", qty, px, None, None, None, sig.rationale))
            elif sig.side == "SELL" and sym in held:
                pos = held.pop(sym)
                px = close * (1 - SLIPPAGE)
                cash += pos.qty * px
                trades.append(PortfolioTrade(day, sym, "SELL", pos.qty, px, pos.qty * (px - pos.avg_cost),
                                             px / pos.avg_cost - 1.0, (day - opened.pop(sym)).days, sig.rationale))
        days.append(day)
        equity.append(cash + sum(p.qty * last.get(s, p.avg_cost) for s, p in held.items()))
        invested += 1 if held else 0
    return PortfolioResult(days, equity, trades, invested)
