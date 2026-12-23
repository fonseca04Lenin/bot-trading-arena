import psycopg
import pytest
from fastapi.testclient import TestClient


def test_metrics_label_routes_by_template_and_report_gauges(client: TestClient, seeded: psycopg.Connection) -> None:
    seeded.execute("INSERT INTO heartbeats (service,last_seen) VALUES ('ingest', now() - interval '90 seconds')")
    assert client.get("/api/bots/breakout").status_code == 200
    assert client.get("/api/bots/momentum").status_code in (200, 404)
    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    text = r.text
    # Two different bots, one series: the label is the route template, not the URL.
    assert 'arena_api_http_requests_total{method="GET",route="/api/bots/{slug}",status="200"}' in text
    assert "/api/bots/breakout" not in text
    assert 'arena_api_http_request_duration_seconds_bucket{le="+Inf",route="/api/bots/{slug}"}' in text
    # Gauges read from the database at scrape time.
    line = next(x for x in text.splitlines() if x.startswith('arena_service_heartbeat_age_seconds{service="ingest"}'))
    assert 89 <= float(line.split()[-1]) <= 120
    assert "arena_last_bar_age_seconds " in text
    assert 'arena_api_db_pool_connections{state="idle"}' in text


def test_metrics_need_the_token_when_one_is_set(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("METRICS_TOKEN", "s3cret")
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer s3cret"}).status_code == 200
