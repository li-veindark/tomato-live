# Tomato Live

Order dispatch and live tracking backend. Built for the competition brief in [BRIEF.md](BRIEF.md).

> Outline. Sections marked TODO are filled in as the project is built.

## Live link

TODO: deployed URL. OpenAPI docs at `/docs`.

## Setup

### With Docker

```bash
cp .env.example .env     # then fill in the values
docker compose up --build
```

This starts postgres, redis (AOF on), runs migrations once, then starts the api on
http://localhost:8000 and the worker.

### Without Docker

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head            # needs Postgres running
uvicorn app.main:app --reload   # api
python -m worker.main           # worker, in a second terminal
```

### Tests

```bash
pytest
```

## Environment variables

See [.env.example](.env.example). TODO: one line per variable.

## Test logins

TODO: how to get tokens (POST /api/eval/actors with EVAL_ENABLED=true).

## Endpoints

| Method | Path | Status |
| --- | --- | --- |
| POST | `/api/orders` | TODO |
| POST | `/api/orders/:id/status` | TODO |
| GET | `/api/orders/:id` | TODO |
| GET | `/api/orders/:id/track` | TODO (SSE or WebSocket: document which here) |
| POST | `/api/riders/:id/location` | TODO |
| GET | `/api/riders/:id/offers` | TODO |
| POST | `/api/riders/:id/offers/:offerId/accept` | TODO |
| POST | `/api/payments/webhook` | TODO |
| POST | `/api/support/ask` | TODO |
| POST | `/api/eval/actors` | TODO |
| GET | `/docs` | Done |
| GET | `/health` | Done |

## Feature status

| Requirement | Status | Notes |
| --- | --- | --- |
| M1 Auth and roles | TODO | |
| M2 Order state machine, idempotency | TODO | |
| M3 Rider locations | TODO | |
| M4 Dispatch | TODO | |
| M5 Live tracking | TODO | |
| M6 Payments | TODO | |
| M7 AI support | TODO | |
| G1 Dispatch race tests | TODO | |
| G2 Simulator | TODO | |
| Bonus | TODO | |

## AI usage log

What I used AI for, what I checked, and what I changed. I wrote the core logic myself.

| Date | Tool | What I asked for | What I kept / changed | How I checked it |
| --- | --- | --- | --- | --- |
| 2026-12-23 | Claude Code | Project skeleton (folders, Docker Compose, config, Alembic setup, /health, one test, doc outlines) and SQLAlchemy models plus the first migration from my schema. No core logic. | TODO | TODO |
