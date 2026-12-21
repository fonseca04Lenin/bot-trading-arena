from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg

from arena_workers.common import db
from arena_workers.common.models import Bar
from arena_workers.scorer.main import prune_old_data

NOW = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)


def _bar(ts: datetime) -> Bar:
    return Bar(ts, 100.0, 101.0, 99.0, 100.5, 10.0)


def _count(conn: psycopg.Connection[dict[str, Any]], timeframe: str) -> int:
    return int(conn.execute("SELECT count(*) AS n FROM bars WHERE timeframe=%s", (timeframe,)).fetchone()["n"])


def test_prune_keeps_recent_rows_and_drops_old_ones(conn: psycopg.Connection[dict[str, Any]]) -> None:
    db.upsert_bars(conn, "SPY", "1Min", [_bar(NOW - timedelta(days=5)), _bar(NOW - timedelta(hours=3))])
    db.upsert_bars(conn, "SPY", "5Min", [_bar(NOW - timedelta(days=200)), _bar(NOW - timedelta(days=60))])
    db.upsert_bars(conn, "SPY", "1Day", [_bar(NOW - timedelta(days=700))])
    conn.execute("INSERT INTO heartbeat_log VALUES ('ingest', %s), ('ingest', %s)",
                 (NOW - timedelta(days=40), NOW - timedelta(days=1)))
    removed = prune_old_data(conn, NOW)
    assert removed == {"bars_1Min": 1, "bars_5Min": 1, "heartbeat_log": 1}
    assert _count(conn, "1Min") == 1 and _count(conn, "5Min") == 1
    assert _count(conn, "1Day") == 1  # daily candles are never pruned
    assert conn.execute("SELECT count(*) AS n FROM heartbeat_log").fetchone()["n"] == 1


def test_heartbeat_writes_one_row_per_minute(conn: psycopg.Connection[dict[str, Any]]) -> None:
    for _ in range(3):
        db.heartbeat(conn, "ingest")
    assert conn.execute("SELECT count(*) AS n FROM heartbeat_log").fetchone()["n"] <= 2  # at most one per minute


def test_unchanged_upsert_does_not_write_a_new_row_version(conn: psycopg.Connection[dict[str, Any]]) -> None:
    bar = _bar(NOW)
    db.upsert_bars(conn, "SPY", "5Min", [bar])
    xmin = conn.execute("SELECT xmin::text AS x FROM bars").fetchone()["x"]
    db.upsert_bars(conn, "SPY", "5Min", [bar])
    assert conn.execute("SELECT xmin::text AS x FROM bars").fetchone()["x"] == xmin
    db.upsert_bars(conn, "SPY", "5Min", [Bar(NOW, 100.0, 101.0, 99.0, 100.9, 10.0)])  # a changed candle still updates
    assert float(conn.execute("SELECT c FROM bars").fetchone()["c"]) == 100.9
