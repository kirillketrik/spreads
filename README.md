# Spreads

A local, self-hosted dashboard for spotting price and funding-rate spreads
across crypto exchanges in real time. It connects directly to each
exchange's public WebSocket feeds, normalizes tickers across spot and perp
markets, and surfaces cross-exchange spread/arbitrage opportunities in a
live-updating table and per-symbol detail view.

![Dashboard screenshot](screenshots/Screenshot_20260707_172513.png)

## What it does

- Streams live order book / ticker / funding data from 8 exchanges via each
  exchange's native WebSocket API (no polling, no third-party aggregator).
- Computes, for every symbol, the best cross-exchange spread across five
  kinds: `spot-spot`, `perp-perp`, `perp-spot`, `basis` (spot vs. its own
  perp), and `funding` (funding-rate differential between two perps).
- Nets each spread against the taker fee schedule of both legs, so the
  table shows a realistic post-fee spread, not just the raw price gap.
- Pushes updates to the browser over WebSocket as an initial snapshot plus
  incremental diffs, so the table stays live without re-fetching or
  re-rendering everything on every tick.
- Persists tick history to SQLite so the per-symbol detail page can chart
  recent price history per exchange.
- Detail view per symbol: live order books side-by-side, a price chart, and
  an exchange picker to compare any subset of venues quoting that symbol.

## Supported exchanges

Binance, Bybit, OKX, MEXC, Bitget, BingX, KuCoin, Toobit — spot and perp
markets, quoted in USDT/USDC/USD.

## Stack

**Backend** — Python 3.12, FastAPI, SQLAlchemy (async) + SQLite (aiosqlite),
raw exchange WebSocket adapters (`ccxt` used only for REST market
discovery), `orjson` for fast (de)serialization, `uv` for dependency
management.

**Frontend** — Next.js 16 (App Router) + React 19, TypeScript, Tailwind CSS
v4, `@tanstack/react-table` for the spread table, Recharts for price
history, shadcn/ui components.

## Project layout

```
backend/
  app/
    adapters/    # one WebSocket client per exchange, normalized to a common Tick
    api/         # REST endpoints + /ws/spreads and /ws/orderbook websockets
    db/          # SQLAlchemy models and the async persistence writer
    engine/      # OrderBookHub (per-symbol order book fan-out) and SpreadEngine
    models/      # Tick, OrderBook, SpreadRow dataclasses
    store/       # in-memory latest-tick / order book stores
    symbols/     # market discovery (which symbols each exchange quotes)
    fees.py      # per-exchange taker fee schedules
    main.py      # FastAPI app + startup wiring (adapters, background tasks)
  tests/
frontend/
  app/           # routes: spread table (/) and symbol detail (/spread/[symbol])
  components/    # SpreadTable, SpreadDetail (order book, chart, selector), ui/
  hooks/         # useSpreadSocket, useOrderBookSocket, usePriceHistory, ...
  lib/           # formatting, spread coloring, exchange links, shared types
screenshots/
justfile         # dev task runner (see below)
```

## Running locally

Requirements: Python 3.12+, [`uv`](https://docs.astral.sh/uv/), Node.js,
and [`just`](https://github.com/casey/just) (optional — you can run the
underlying commands directly).

```bash
just install   # uv sync (backend) + npm install (frontend)
just dev       # runs backend (:8000) and frontend (:3000) together
```

Or individually:

```bash
just backend   # uvicorn app.main:app --reload --port 8000
just frontend  # next dev --port 3000

just test      # backend test suite (pytest)
just lint      # frontend lint (eslint)
```

The frontend expects the backend at `http://localhost:8000` (see CORS
config in `backend/app/main.py`) and connects to `/ws/spreads` and
`/ws/orderbook` for live data.

## How it works

On startup, the backend discovers which symbols each enabled exchange
quotes (`app/symbols/discovery.py`), then spins up one long-lived adapter
task per exchange that streams ticks into an in-memory `MarketStore`. A
`SpreadEngine` recomputes the best cross-exchange spread per symbol/kind on
demand; a broadcast loop diffs each new computation against the last
broadcast state and pushes only the delta to connected clients over
`/ws/spreads`. Order books are handled separately and per-connection: the
`/ws/orderbook` endpoint subscribes a client's socket directly to the
`OrderBookHub` for just the exchanges/symbol it asked for, rather than
broadcasting every order book to everyone. A background writer periodically
snapshots ticks and spreads to SQLite for the history endpoint.
