# Run `just` to list recipes.
default:
    @just --list

# Install backend (uv) and frontend (npm) dependencies.
install:
    cd backend && uv sync
    cd frontend && npm install

# Run the FastAPI backend with auto-reload on http://localhost:8000
backend:
    cd backend && uv run uvicorn app.main:app --reload --port 8000

# Run the Next.js frontend dev server on http://localhost:3000
frontend:
    cd frontend && npm run dev

# Run backend + frontend together; Ctrl+C stops both.
dev:
    #!/usr/bin/env bash
    set -euo pipefail
    trap 'kill 0' EXIT
    (cd backend && uv run uvicorn app.main:app --reload --port 8000) &
    (cd frontend && npm run dev) &
    wait

# Run backend test suite.
test:
    cd backend && uv run pytest

# Lint the frontend.
lint:
    cd frontend && npm run lint
