# Monitoring

Every service answers a Prometheus scrape, and a Grafana dashboard plus alert rules sit on top. The point is to answer
"is it alive, is it fast, and why was that order refused?" without reading logs.

## Run it

```bash
make dev          # the services, as usual
make monitoring   # Prometheus http://localhost:9090 and Grafana http://localhost:3001 (needs Docker)
```

Grafana opens on the **Arena overview** dashboard (anonymous viewer; the admin password is `arena`). Prometheus loads
the alert rules from `deploy/monitoring/prometheus/alerts.yml`; firing alerts show at http://localhost:9090/alerts.

A local Kubernetes cluster runs the same stack end to end: `make k8s-up` (needs Docker, kind and kubectl). It builds the
two images, creates a kind cluster, applies `deploy/k8s`, and prints the port-forward commands.

## What is measured

| Service | Endpoint | Series |
|---|---|---|
| Execution (Rust) | `:8081/metrics` | Orders decided by outcome and bucketed reject reason; fills by side; place-order and broker-call latency histograms; broker calls by result; idempotent replays; stale-order sweeper runs; HTTP requests and latency by route; database pool use; plus the earlier order counts and p50/p95 signal-to-submit latency read from the database |
| API (FastAPI) | `:8000/metrics` | Requests and latency by route template; WebSocket clients and events pushed; Postgres NOTIFY events and LISTEN reconnects; database pool use; and, read from the database at each scrape, the heartbeat age of every service and the age of the newest price bar and signal |

The workers (ingest, strategies, scorer) have no endpoint of their own. They already write a heartbeat row every 30
seconds, and the API turns those rows into `arena_service_heartbeat_age_seconds`. A worker that has died cannot report
that it died; a heartbeat that stops advancing can be seen by anyone, so that is what the alert watches.

Label values are fixed and short (route templates like `/api/bots/{slug}`, bucketed reject reasons like
`insufficient_cash` or `cooldown`, broker names), so the number of series stays small however many bots or requests exist.

## Alerts

| Alert | Fires when |
|---|---|
| `ArenaServiceDown` | Prometheus cannot scrape the execution service or the API for 2 minutes |
| `ArenaHeartbeatStale` | Any service has not written a heartbeat for 2 minutes |
| `ArenaMarketDataStale` | No new price bar for 15 minutes |
| `ArenaOrderLatencyHigh` | p95 time to place an order is above 1 second for 5 minutes |
| `ArenaBrokerErrors` | The broker returned errors for 10 minutes |
| `ArenaApiErrorRateHigh` | More than 5% of API requests fail for 5 minutes |
| `ArenaApiPoolExhausted` | Requests wait for a database connection for 5 minutes |

## Securing it in production

The execution service is internal, so its `/metrics` is open to the cluster. The API is public, so set `METRICS_TOKEN` on it:
`/metrics` then needs `Authorization: Bearer <token>`. Put the same value where Prometheus can read it (see the commented
`authorization` block in `deploy/monitoring/prometheus/prometheus.yml`).

## Changing the dashboard

The dashboard is generated: edit `deploy/monitoring/grafana/build_dashboard.py` and run it. CI fails if the committed
JSON differs from what the script produces.

## What has and has not been run

Run and passing: the Rust unit and integration tests (including a test that the new series appear after orders are
placed, repeated and refused), the API and worker test suites, and both `/metrics` outputs parsed by the Prometheus
text-format parser while the whole stack was running with real orders flowing.
Checked for syntax and cross-references only, not started: the Prometheus config, alert rules, Grafana provisioning,
dashboard JSON and the Kubernetes manifests.
