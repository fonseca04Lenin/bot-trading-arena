#!/usr/bin/env python3
"""Writes arena-overview.json. Edit the panels here and rerun; hand-editing the JSON is painful.

    python3 deploy/monitoring/grafana/build_dashboard.py
"""

import json
from pathlib import Path
from typing import Any

DS = {"type": "prometheus", "uid": "prometheus"}
panels: list[dict[str, Any]] = []
_id = 0


def _next() -> int:
    global _id
    _id += 1
    return _id


def _targets(exprs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    return [{"datasource": DS, "expr": e, "legendFormat": legend, "refId": chr(65 + i)}
            for i, (e, legend) in enumerate(exprs)]


def stat(title: str, expr: str, x: int, y: int, unit: str = "short", steps: list[tuple[Any, str]] | None = None,
         w: int = 6) -> None:
    steps = steps or [(None, "green")]
    panels.append({
        "id": _next(), "type": "stat", "title": title, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": 4},
        "targets": _targets([(expr, "")]),
        "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute",
                                     "steps": [{"color": c, "value": v} for v, c in steps]}}, "overrides": []},
        "options": {"colorMode": "background", "graphMode": "none", "reduceOptions": {"calcs": ["lastNotNull"]}},
    })


def graph(title: str, exprs: list[tuple[str, str]], x: int, y: int, unit: str = "short", w: int = 12, h: int = 8,
          stack: bool = False, bars: bool = False) -> None:
    custom: dict[str, Any] = {"lineWidth": 1, "fillOpacity": 20 if (stack or bars) else 8}
    if stack:
        custom["stacking"] = {"mode": "normal", "group": "A"}
    if bars:
        custom["drawStyle"] = "bars"
    panels.append({
        "id": _next(), "type": "timeseries", "title": title, "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": _targets(exprs),
        "fieldConfig": {"defaults": {"unit": unit, "custom": custom}, "overrides": []},
        "options": {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["lastNotNull", "max"]},
                    "tooltip": {"mode": "multi"}},
    })


def row(title: str, y: int) -> None:
    panels.append({"id": _next(), "type": "row", "title": title, "collapsed": False,
                   "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []})


def q(quantile: float, metric: str, by: str = "") -> str:
    group = f"le, {by}" if by else "le"
    return f"histogram_quantile({quantile}, sum by ({group}) (rate({metric}_bucket[5m])))"


row("Is it alive?", 0)
UP = [(None, "red"), (1, "green")]
stat("Execution service", 'max(up{job="arena-execution"})', 0, 1, steps=UP)
stat("API", 'max(up{job="arena-api"})', 6, 1, steps=UP)
stat("Oldest service heartbeat", "max(arena_service_heartbeat_age_seconds)", 12, 1, "s",
     [(None, "green"), (120, "orange"), (300, "red")])
stat("Newest price bar", "arena_last_bar_age_seconds", 18, 1, "s", [(None, "green"), (900, "orange"), (3600, "red")])
graph("Heartbeat age by service", [("arena_service_heartbeat_age_seconds", "{{service}}")], 0, 5, "s")
graph("Age of newest signal", [("arena_last_signal_age_seconds", "signal")], 12, 5, "s")

row("Orders and risk rules", 13)
graph("Orders decided per minute", [
    ('sum by (outcome) (rate(arena_order_decisions_total[5m])) * 60', "{{outcome}}")], 0, 14, stack=True)
graph("Why orders were rejected (per minute)", [
    ('sum by (reason) (rate(arena_order_decisions_total{outcome="rejected"}[15m])) * 60', "{{reason}}")],
    12, 14, stack=True)
graph("Fills per minute", [('sum by (side) (rate(arena_fills_total[5m])) * 60', "{{side}}")], 0, 22, stack=True)
graph("Broker calls by result (per minute)", [
    ('sum by (broker, result) (rate(arena_broker_calls_total[5m])) * 60', "{{broker}} {{result}}")], 12, 22)

row("Latency", 30)
graph("Place-order latency", [
    (q(0.5, "arena_place_order_duration_seconds"), "p50"),
    (q(0.95, "arena_place_order_duration_seconds"), "p95"),
    (q(0.99, "arena_place_order_duration_seconds"), "p99")], 0, 31, "s")
graph("Broker call latency (p95)", [(q(0.95, "arena_broker_call_duration_seconds", "broker"), "{{broker}}")],
      12, 31, "s")
graph("Signal to submit, from the database (ms)", [
    ('arena_signal_to_submit_ms{quantile="0.5"}', "p50"), ('arena_signal_to_submit_ms{quantile="0.95"}', "p95")],
    0, 39, "ms")
graph("Execution HTTP latency (p95)", [(q(0.95, "arena_http_request_duration_seconds", "route"), "{{route}}")],
      12, 39, "s")

row("API", 47)
graph("Requests per second by route", [
    ('sum by (route) (rate(arena_api_http_requests_total[5m]))', "{{route}}")], 0, 48, "reqps")
graph("API latency (p95) by route", [(q(0.95, "arena_api_http_request_duration_seconds", "route"), "{{route}}")],
      12, 48, "s")
graph("Share of API requests failing (5xx)", [(
    'sum(rate(arena_api_http_requests_total{status=~"5.."}[5m])) / '
    'clamp_min(sum(rate(arena_api_http_requests_total[5m])), 0.001)', "5xx")], 0, 56, "percentunit")
graph("WebSocket clients and events", [
    ("arena_api_websocket_clients", "clients"),
    ("sum(rate(arena_api_websocket_events_total[5m]))", "events/s")], 12, 56)

row("Database and background work", 64)
graph("Execution database pool", [("arena_db_pool_connections", "{{state}}")], 0, 65, stack=True)
graph("API database pool", [("arena_api_db_pool_connections", "{{state}}"),
                            ("arena_api_db_pool_requests_waiting", "waiting")], 12, 65)
graph("Repeated order requests answered from storage (per minute)", [
    ("rate(arena_order_idempotent_replays_total[15m]) * 60", "idempotent replays")], 0, 73)
graph("Stale-order sweeper runs (per hour)", [
    ('sum by (result) (rate(arena_reconcile_runs_total[1h])) * 3600', "{{result}}"),
    ("rate(arena_reconcile_settled_total[1h]) * 3600", "orders settled")], 12, 73)

dashboard = {
    "uid": "arena-overview", "title": "Arena overview", "tags": ["arena"], "timezone": "browser",
    "schemaVersion": 39, "version": 1, "refresh": "30s", "time": {"from": "now-6h", "to": "now"},
    "templating": {"list": []}, "annotations": {"list": []}, "panels": panels,
}

if __name__ == "__main__":
    out = Path(__file__).parent / "dashboards" / "arena-overview.json"
    out.write_text(json.dumps(dashboard, indent=2) + "\n")
    print(f"wrote {out} with {len(panels)} panels")
