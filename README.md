# Paper Trading Arena

Imagine a fantasy-sports league where the players are trading bots. Seven bots each follow a simple rulebook and trade pretend money on real stock prices, and every trade comes with a one-sentence explanation, in plain English, of why the bot made it. The site is laid out like a daily newspaper: a leaderboard, a live feed of trades, and a tool for testing how a strategy would have done in the past. No real money is ever used. I built it to learn how a system that handles money stays correct when many things are happening at once.


[![CI](https://github.com/fonseca04Lenin/bot-trading-arena/actions/workflows/ci.yml/badge.svg)](https://github.com/fonseca04Lenin/bot-trading-arena/actions/workflows/ci.yml)

> **Status:** deployed. The site runs on Vercel, the API and workers on Railway (five services) and the data on Neon.
> The seven bots trade Alpaca **paper** accounts only; there is no live-money mode.

**A live website where seven rule-based trading bots compete with paper money in real time. Every trade comes with a plain-English explanation of why the bot made it.**

**Live site: [bot-trading-arena.vercel.app](https://bot-trading-arena.vercel.app)**

![The Arena Daily front page, live](docs/screenshots/live-front-page.png)

The site is laid out as a daily newspaper, *The Arena Daily*: a leaderboard called The Form, a trade feed called The Wire, and a backtester called The Handicapper's Desk.

The day and night editions below are from a local run on synthetic prices.

| Day edition | Night edition |
|---|---|
| ![Front page, day](docs/screenshots/front-desktop-day.png) | ![Front page, night](docs/screenshots/front-desktop-night.png) |

## Architecture

```mermaid
flowchart LR
  A[Alpaca market data] --> I[ingest worker<br/>Python]
  I -->|bars| DB[(Postgres)]
  I -->|NOTIFY bar_closed| S[strategy workers<br/>7 rule bots]
  S -->|signal| X[execution service<br/>Rust / Axum]
  X -->|sim fills| DB
  X -->|paper orders| AP[Alpaca paper API]
  DB --> SC[scorer]
  SC --> DB
  DB --> API[FastAPI + WebSocket]
  API --> W[Next.js web app]
```

More detail in [docs/architecture.md](docs/architecture.md).

## What's interesting technically

1. **A Rust execution service** (Axum, sqlx, `rust_decimal`): idempotent order handling, the risk rules as pure functions, and one database transaction for each fill, position and cash change. It exits at startup unless it points at Alpaca's *paper* endpoint, and there is no live mode.
2. **A parked LLM agent built like a production feature.** The live Analyst is driven by an open-source forecasting model (Kronos) running on a CPU, so the site costs nothing in API calls, but its LLM version is kept in the repo. Four read-only tools, a strict output contract validated with Pydantic, and guardrails in code: cited numbers must match what the tools returned, the universe and sizing are re-checked, and any schema failure turns the whole run into HOLD. Every run is logged with tokens and latency, and a daily call budget caps cost.
3. **Evals that run in CI without spending money.** 18 frozen scenarios (oversold dips, full portfolios, missing data, stale markets, adversarial outputs) replay recorded responses. The adversarial scenarios prove the guardrails drop bad proposals. See [evals/analyst/REPORT.md](evals/analyst/REPORT.md).
4. **One source of truth for strategies.** Strategies are pure functions, so the backtester and the live workers run the same code, and a test checks both produce the same signals.
5. **Event-driven with plain Postgres.** `LISTEN/NOTIFY` carries bar-closed, trade and equity events from workers to the WebSocket gateway; no Redis or Kafka.

## Run it locally

You need Python 3.12, Rust, Node 22 and Postgres 16 (Docker or Homebrew).

```bash
make setup      # venv, Python packages, npm install
make dev        # Postgres, migrations, execution, ingest, strategies, scorer, analyst, API, web
```

Open http://localhost:3000. With no API keys, prices come from a synthetic random walk
(`MARKET_DATA_SOURCE=synthetic`, refused in production).
Copy `.env.example` to `.env` to add keys. Stop everything with `make stop`.

## Monitoring

Both services expose Prometheus metrics, and a Grafana dashboard and alert rules ship in the repo. `make monitoring` starts
Prometheus and Grafana next to `make dev`; `make k8s-up` runs the whole stack in a local Kubernetes cluster. What is
measured, the alerts, and how to secure `/metrics` in production are in [docs/monitoring.md](docs/monitoring.md).

## Tests

```bash
make test       # pytest (workers + API), cargo test, vitest
make lint       # ruff, mypy --strict, cargo fmt/clippy -D warnings, eslint, tsc
make eval       # replay the Analyst evals from recorded cassettes
make eval-live  # re-record the evals against the real model (spends money)
cd apps/web && npm run e2e   # Playwright smoke tests against a running stack
```

## Layout

```
apps/web/            Next.js front end
services/api/        FastAPI REST + WebSocket
services/workers/    ingest, strategies, scorer, analyst (Python package arena_workers)
services/execution/  Rust execution service
db/migrations/       dbmate-format SQL
evals/analyst/       scenarios, cassettes, runner, report
docs/                architecture, screenshots, resume numbers
```

## Credits

The execution service was written fresh for this project. It follows the design of the author's earlier
[alpaca-webhook-rs](https://github.com/fonseca04Lenin/alpaca-webhook-rs), whose code was not available when this was built.
Market data: Alpaca / IEX. Paper money only; not financial advice. MIT licensed.
