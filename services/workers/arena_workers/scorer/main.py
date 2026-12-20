import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg

from ..common import db, metrics
from ..common.universe import UNIVERSE
from ..report.daily import maybe_send_daily

log = logging.getLogger("scorer")


def snapshot_equity(conn: psycopg.Connection[dict[str, Any]], now: datetime | None = None) -> int:
    """Write one equity snapshot per bot: cash + positions marked to the latest price."""
    ts = (now or datetime.now(UTC)).replace(second=0, microsecond=0)
    prices = {sym: p for sym in UNIVERSE if (p := db.latest_price(conn, sym)) is not None}
    n = 0
    for bot in conn.execute("SELECT id FROM bots").fetchall():
        cash = conn.execute("SELECT amount FROM cash WHERE bot_id=%s", (bot["id"],)).fetchone()
        if cash is None:
            continue
        pos = conn.execute("SELECT symbol, qty, avg_cost FROM positions WHERE bot_id=%s AND qty <> 0",
                           (bot["id"],)).fetchall()
        held = [(float(p["qty"]), prices.get(p["symbol"], float(p["avg_cost"]))) for p in pos]
        eq = metrics.equity_of(float(cash["amount"]), held)
        conn.execute(
            """INSERT INTO equity_snapshots (bot_id, ts, equity) VALUES (%s,%s,%s)
               ON CONFLICT (bot_id, ts) DO UPDATE SET equity = EXCLUDED.equity""",
            (bot["id"], ts, round(eq, 4)))
        n += 1
    conn.execute("SELECT pg_notify('equity_tick', %s)", (ts.isoformat(),))
    return n


# How long each kind of row is kept. Neon's free plan holds 0.5 GB, and the candle tables grow all day, every day.
# One-minute candles are only read for the latest price, so two days is plenty. Five-minute candles feed the
# strategies, the charts and the daily rebuild; the ingest backfill restores 90 days, so keep a little more than that.
# Heartbeats feed the 30-day uptime figure.
RETENTION: dict[str, timedelta] = {
    "1Min": timedelta(days=2),
    "5Min": timedelta(days=120),
    "heartbeat_log": timedelta(days=31),
}


def prune_old_data(conn: psycopg.Connection[dict[str, Any]], now: datetime | None = None) -> dict[str, int]:
    """Delete rows past their retention window. Returns how many were removed from each table."""
    now = now or datetime.now(UTC)
    removed: dict[str, int] = {}
    for tf in ("1Min", "5Min"):
        cur = conn.execute("DELETE FROM bars WHERE timeframe = %s AND ts < %s", (tf, now - RETENTION[tf]))
        removed[f"bars_{tf}"] = cur.rowcount
    cur = conn.execute("DELETE FROM heartbeat_log WHERE ts < %s", (now - RETENTION["heartbeat_log"],))
    removed["heartbeat_log"] = cur.rowcount
    return removed


SNAPSHOT_EVERY = timedelta(minutes=5)
_last_snapshot: datetime | None = None


def tick(conn: psycopg.Connection[dict[str, Any]]) -> None:
    global _last_snapshot
    now = datetime.now(UTC)
    maybe_send_daily(conn, now)
    if _last_snapshot is not None and now - _last_snapshot < SNAPSHOT_EVERY:
        return
    _last_snapshot = now
    n = snapshot_equity(conn, now)
    removed = prune_old_data(conn, now)
    log.info("snapshots=%d pruned=%s", n, removed)


def run() -> None:
    db.run_forever("scorer", tick, interval=30.0)
