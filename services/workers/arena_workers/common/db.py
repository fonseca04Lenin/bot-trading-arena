import json
import logging
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from datetime import time as dtime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .clock import ET
from .config import load_settings
from .models import Bar, Position

# Circuit breakers the execution service applies to a bot that sets them: no new positions once it is down 3% on
# the day, or 30% below its best-ever equity. Exits are never blocked.
BREAKERS: dict[str, Any] = {"daily_loss_limit": 0.03, "max_drawdown": 0.30}
# The Crossover trades daily candles, sizes each position so it moves about 0.3% of equity a day, and may put up to
# 20% of equity in one symbol (the execution service reads `max_position_pct` too). See strategies/rules.py for why.
# `stop_loss` sells a position that closes that far below its cost: 8% for the Crossover, 10% for the Rubber Band,
# which buys sharp drops and needs more room. Both only look at the daily close.
DAILY_TREND: dict[str, Any] = {"timeframe": "1Day", "risk_per_day": 0.003, "max_position_pct": 0.20,
                               "stop_loss": 0.08, **BREAKERS}

BOT_SEED: list[dict[str, Any]] = [
    {"slug": "crossover", "name": "The Crossover", "kind": "crossover", "broker": "alpaca_paper",
     "params": {"fast": 20, "slow": 50, **DAILY_TREND}, "silks": {"pattern": "quartered", "colors": ["ink", "spot"]}},
    {"slug": "rubber-band", "name": "The Rubber Band", "kind": "rubber-band", "broker": "sim",
     "params": {"period": 2, "buy_below": 10, "trend": 200, "exit_ma": 5, "timeframe": "1Day",
                "risk_per_day": 0.004, "max_position_pct": 0.20, "stop_loss": 0.10, **BREAKERS},
     "silks": {"pattern": "hooped", "colors": ["ochre", "ink"]}},
    {"slug": "breakout", "name": "The Breakout", "kind": "breakout", "broker": "sim",
     "params": {"entry": 20, "exit": 10}, "silks": {"pattern": "chevron", "colors": ["slate", "paper"]}},
    {"slug": "index", "name": "The Index", "kind": "index", "broker": "sim",
     "params": {"risk_profile": "benchmark"}, "silks": {"pattern": "sash", "colors": ["olive", "paper"]}},
    {"slug": "analyst", "name": "The Analyst", "kind": "llm", "broker": "sim",
     "params": {"allow_short": True, "model": "grok"},
     "silks": {"pattern": "diamonds", "colors": ["oxblood", "paper"]}},
    {"slug": "quant", "name": "The Quant", "kind": "stat-arb", "broker": "sim",
     "params": {"window": 60, "entry": 1.25, "exit": 0.5, "max_half_life": 30, "target_vol": 0.2, "stop_loss": 0.03},
     "silks": {"pattern": "sash", "colors": ["slate", "ochre"]}},
    {"slug": "orb", "name": "The Day Trader", "kind": "orb", "broker": "sim",
     # Sizes each short so a stop-out costs about 0.3% of equity, up to 20% of equity in one position, and the five
     # positions may together short up to all of its equity (the execution service reads `max_position_pct` and
     # `max_short_book` too). It enters once a day and is flat by the close, so the daily-loss breaker is a backstop.
     "params": {"allow_short": True, "allow_long": False, "risk_pct": 0.003, "min_range": 0.0005, "max_range": 0.015,
                "max_position_pct": 0.20, "max_short_book": 1.0, "daily_loss_limit": 0.03},
     "silks": {"pattern": "quartered", "colors": ["oxblood", "ochre"]}},
]
STARTING_CASH = 100_000


CONNECT_TIMEOUT = 10  # seconds: an unreachable database must fail fast so the retry loop below can try again
RETRY_BASE, RETRY_CAP = 5.0, 60.0  # seconds between attempts, doubling up to the cap
HEALTHY_AFTER = 120.0  # a run that lasted this long was healthy, so the next failure starts the backoff over


def connect(autocommit: bool = True) -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(load_settings().database_url, autocommit=autocommit, row_factory=dict_row,
                           connect_timeout=CONNECT_TIMEOUT)


def keep_running(log: logging.Logger, serve: Callable[[], None], *, sleep: Callable[[float], None] = time.sleep,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
    """Run `serve` and run it again whenever the database cannot be reached, instead of letting the service die.

    On Nov 22 Railway lost its route to Neon: `serve` failed on its first connection, the process exited, and
    Railway gave up restarting it, so ingest and the strategy worker stayed down for a day. Only connection
    failures are retried. Any other error is a bug and still stops the service, so it shows up as a crash.
    """
    delay = RETRY_BASE
    while True:
        started = monotonic()
        try:
            serve()
            return
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            if monotonic() - started >= HEALTHY_AFTER:
                delay = RETRY_BASE
            log.error("database unavailable (%s); retrying in %.0fs", str(exc).splitlines()[0][:200], delay)
            sleep(delay)
            delay = min(RETRY_CAP, delay * 2)


def configure_logging(service: str) -> logging.Logger:
    class JsonFormatter(logging.Formatter):
        def format(self, record: logging.LogRecord) -> str:
            return json.dumps({"ts": datetime.now(UTC).isoformat(), "service": service,
                               "level": record.levelname, "msg": record.getMessage()})

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    return logging.getLogger(service)


def seed_bots(conn: psycopg.Connection[dict[str, Any]]) -> None:
    for b in BOT_SEED:
        row = conn.execute(
            """INSERT INTO bots (slug, name, strategy_kind, params, silks, starting_cash, broker)
               VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (slug) DO UPDATE SET strategy_kind=EXCLUDED.strategy_kind, params=EXCLUDED.params
               RETURNING id, (xmax = 0) AS inserted""",
            (b["slug"], b["name"], b["kind"], json.dumps(b["params"]), json.dumps(b["silks"]),
             STARTING_CASH, b["broker"]),
        ).fetchone()
        if row and row["inserted"]:
            conn.execute("INSERT INTO cash (bot_id, amount) VALUES (%s, %s)", (row["id"], STARTING_CASH))


def heartbeat(conn: psycopg.Connection[dict[str, Any]], service: str, info: dict[str, Any] | None = None) -> None:
    now = datetime.now(UTC)
    conn.execute(
        """INSERT INTO heartbeats (service, last_seen, info) VALUES (%s,%s,%s)
           ON CONFLICT (service) DO UPDATE SET last_seen = EXCLUDED.last_seen, info = EXCLUDED.info""",
        (service, now, json.dumps(info or {})),
    )
    # One row per minute is all the uptime figure counts; a row every 30 seconds just doubled the table.
    conn.execute("INSERT INTO heartbeat_log (service, ts) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                 (service, now.replace(second=0, microsecond=0)))


def upsert_bars(conn: psycopg.Connection[dict[str, Any]], symbol: str, timeframe: str, bars: Sequence[Bar]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO bars (symbol,timeframe,ts,o,h,l,c,v) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (symbol,timeframe,ts) DO UPDATE SET o=EXCLUDED.o,h=EXCLUDED.h,
               l=EXCLUDED.l,c=EXCLUDED.c,v=EXCLUDED.v
               WHERE (bars.o,bars.h,bars.l,bars.c,bars.v) IS DISTINCT FROM
                     (EXCLUDED.o,EXCLUDED.h,EXCLUDED.l,EXCLUDED.c,EXCLUDED.v)""",
            [(symbol, timeframe, b.ts, b.o, b.h, b.l, b.c, b.v) for b in bars],
        )


def load_bars(conn: psycopg.Connection[dict[str, Any]], symbol: str, timeframe: str, limit: int,
              start: datetime | None = None, end: datetime | None = None) -> list[Bar]:
    rows = conn.execute(
        """SELECT ts,o,h,l,c,v FROM (
             SELECT ts,o,h,l,c,v FROM bars WHERE symbol=%s AND timeframe=%s
               AND (%s::timestamptz IS NULL OR ts >= %s) AND (%s::timestamptz IS NULL OR ts <= %s)
             ORDER BY ts DESC LIMIT %s) t ORDER BY ts""",
        (symbol, timeframe, start, start, end, end, limit),
    ).fetchall()
    return [Bar(r["ts"], float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"])) for r in rows]


def merge_daily(stored: Sequence[Bar], rebuilt: Sequence[tuple[date, Bar]], limit: int) -> list[Bar]:
    """Daily candles, oldest first: stored ones up to where the rebuilt ones start, then the rebuilt ones.

    `rebuilt` are days put together from five-minute candles, the last of which is today so far. The first rebuilt
    day is dropped because the five-minute history usually starts part-way through it.
    """
    days = list(rebuilt[1:])
    if not days:
        return list(stored)[-limit:]
    first = days[0][0]
    older = [b for b in stored if b.ts.astimezone(ET).date() < first]
    return (older + [b for _, b in days])[-limit:]


def load_daily(conn: psycopg.Connection[dict[str, Any]], symbol: str, limit: int) -> list[Bar]:
    """Daily candles ending with today's candle so far.

    The stored daily candles are only refreshed when ingest restarts, so recent days are rebuilt from five-minute
    candles (regular session only for equities) and the stored ones fill in the older history.
    """
    session = "" if "/" in symbol else (
        "AND (ts AT TIME ZONE 'America/New_York')::time >= '09:30' "
        "AND (ts AT TIME ZONE 'America/New_York')::time < '16:00'")
    rows = conn.execute(
        f"""SELECT (ts AT TIME ZONE 'America/New_York')::date AS d, (array_agg(o ORDER BY ts))[1] AS o,
                   max(h) AS h, min(l) AS l, (array_agg(c ORDER BY ts DESC))[1] AS c, sum(v) AS v
            FROM bars WHERE symbol=%s AND timeframe='5Min' AND ts > %s {session}
            GROUP BY d ORDER BY d""",
        (symbol, datetime.now(UTC) - timedelta(days=120))).fetchall()
    rebuilt = [(r["d"], Bar(datetime.combine(r["d"], dtime(0), ET).astimezone(UTC), float(r["o"]), float(r["h"]),
                            float(r["l"]), float(r["c"]), float(r["v"]))) for r in rows]
    return merge_daily(load_bars(conn, symbol, "1Day", limit), rebuilt, limit)


def load_position(conn: psycopg.Connection[dict[str, Any]], bot_id: int, symbol: str) -> Position | None:
    r = conn.execute("SELECT qty, avg_cost FROM positions WHERE bot_id=%s AND symbol=%s AND qty <> 0",
                     (bot_id, symbol)).fetchone()
    return Position(symbol, float(r["qty"]), float(r["avg_cost"])) if r else None


def latest_price(conn: psycopg.Connection[dict[str, Any]], symbol: str) -> float | None:
    r = conn.execute(
        "SELECT c FROM bars WHERE symbol=%s AND timeframe IN ('1Min','5Min') ORDER BY ts DESC LIMIT 1",
        (symbol,)).fetchone()
    return float(r["c"]) if r else None


def run_forever(service: str, tick: Any, interval: float = 30.0) -> None:
    """Heartbeat plus a per-iteration callable; reconnects on DB errors."""
    log = configure_logging(service)
    while True:
        try:
            with connect() as conn:
                seed_bots(conn)
                while True:
                    heartbeat(conn, service)
                    tick(conn)
                    time.sleep(interval)
        except psycopg.Error as exc:
            log.error("database error: %s", exc)
            time.sleep(5)
