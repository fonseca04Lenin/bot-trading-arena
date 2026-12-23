"""Prometheus metrics for the API, served at /metrics.

Two kinds of series. Counters and histograms are updated as requests and events happen. Gauges that describe the
rest of the system (how long since each service last checked in, how old the newest price bar is) are read from
the database when Prometheus scrapes, so they stay correct even when a worker has died and can no longer report.
"""

from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

from . import db

REGISTRY = CollectorRegistry()

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)

HTTP_REQUESTS = Counter(
    "arena_api_http_requests_total", "API requests by method, route template and status code.",
    ["method", "route", "status"], registry=REGISTRY)
HTTP_LATENCY = Histogram(
    "arena_api_http_request_duration_seconds", "API request duration in seconds, by route template.",
    ["route"], buckets=LATENCY_BUCKETS, registry=REGISTRY)
WS_CLIENTS = Gauge(
    "arena_api_websocket_clients", "WebSocket clients currently connected.", registry=REGISTRY)
WS_EVENTS = Counter(
    "arena_api_websocket_events_total", "Events pushed to WebSocket clients, by channel.",
    ["channel"], registry=REGISTRY)
NOTIFY_EVENTS = Counter(
    "arena_api_pg_notify_events_total", "Postgres NOTIFY events received, by channel.",
    ["channel"], registry=REGISTRY)
LISTEN_ERRORS = Counter(
    "arena_api_pg_listen_errors_total", "Times the Postgres LISTEN connection failed and was reopened.",
    registry=REGISTRY)

HEARTBEAT_AGE = Gauge(
    "arena_service_heartbeat_age_seconds", "Seconds since each service last wrote its heartbeat row.",
    ["service"], registry=REGISTRY)
LAST_BAR_AGE = Gauge(
    "arena_last_bar_age_seconds", "Seconds since the newest 1-minute or 5-minute price bar.", registry=REGISTRY)
LAST_SIGNAL_AGE = Gauge(
    "arena_last_signal_age_seconds", "Seconds since the newest trading signal.", registry=REGISTRY)
DB_POOL = Gauge(
    "arena_api_db_pool_connections", "API database pool connections by state.", ["state"], registry=REGISTRY)
DB_POOL_WAITING = Gauge(
    "arena_api_db_pool_requests_waiting", "Requests waiting for a free API database connection.",
    registry=REGISTRY)


async def refresh_gauges() -> None:
    """Reads the figures that describe the rest of the system. Called once per scrape."""
    HEARTBEAT_AGE.clear()
    for row in await db.fetch("SELECT service, extract(epoch FROM now() - last_seen)::float8 AS age FROM heartbeats"):
        HEARTBEAT_AGE.labels(row["service"]).set(float(row["age"]))
    bar = await db.fetchone("SELECT extract(epoch FROM now() - max(ts))::float8 AS age FROM bars "
                            "WHERE timeframe IN ('1Min','5Min')")
    if bar and bar["age"] is not None:
        # The synthetic feed used by `make dev` runs ahead of the clock, which would give a negative age.
        LAST_BAR_AGE.set(max(0.0, float(bar["age"])))
    sig = await db.fetchone("SELECT extract(epoch FROM now() - max(created_at))::float8 AS age FROM signals")
    if sig and sig["age"] is not None:
        LAST_SIGNAL_AGE.set(max(0.0, float(sig["age"])))
    stats: dict[str, Any] = db.pool_stats()
    free = int(stats.get("pool_available", 0))
    size = int(stats.get("pool_size", 0))
    DB_POOL.labels("idle").set(free)
    DB_POOL.labels("busy").set(max(size - free, 0))
    DB_POOL_WAITING.set(int(stats.get("requests_waiting", 0)))


async def render() -> tuple[bytes, str]:
    await refresh_gauges()
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST


__all__ = ["HTTP_LATENCY", "HTTP_REQUESTS", "LISTEN_ERRORS", "NOTIFY_EVENTS", "WS_CLIENTS", "WS_EVENTS",
           "refresh_gauges", "render"]
