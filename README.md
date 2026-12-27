# Tomato Live

Order dispatch and live tracking backend, built for the competition brief in [BRIEF.md](BRIEF.md).

When food is ready, a background worker offers the order to the nearest free rider. If the rider does not accept within 30 seconds, it goes to the next one. No order goes to two riders, and no rider gets more orders than they can carry.

**Stack:** FastAPI, Postgres, Redis and a plain Python worker. How it works: [ARCHITECTURE.md](ARCHITECTURE.md).

## Live link

- **API:** https://tomato-live-production-27f9ec02.up.railway.app
- **OpenAPI docs:** https://tomato-live-production-27f9ec02.up.railway.app/docs

## Test logins

The password for every test user is `Test@1234`.

| Role | Email |
| --- | --- |
| Customer | `customer@example.com` |
| Restaurant | `restaurant@example.com` |
| Rider | `rider@example.com` |
| Admin | `admin@example.com` |

1. Call `POST /api/auth/login` with the email and password. The reply has `access_token` and the user's `id`.
2. In `/docs`, click **Authorize** and paste the token. Tokens last 24 hours.

To get many users with tokens at once, call `POST /api/eval/actors`. It is turned on for the live link.

[docs/live-tests.md](docs/live-tests.md) has a test case with its payload for every endpoint, including a whole trip from order to delivery.

## Endpoints

| Method | Path | Who | Status |
| --- | --- | --- | --- |
| POST | `/api/auth/login` | Anyone | Done |
| GET | `/api/auth/me` | Any logged-in user | Done |
| POST | `/api/orders` | Customer, with an `Idempotency-Key` header | Done |
| GET | `/api/orders/:id` | The order's customer, restaurant or rider, or an admin | Done |
| POST | `/api/orders/:id/status` | Depends on the change | Done |
| GET | `/api/orders/:id/track` | The order's customer, restaurant or rider, or an admin | Done, see [Live tracking](#live-tracking) |
| POST | `/api/riders/:id/location` | That rider | Done |
| GET | `/api/riders/:id/offers` | That rider | Done |
| POST | `/api/riders/:id/offers/:offerId/accept` | That rider | Done |
| POST | `/api/payments/webhook` | Payment provider, signed | Done |
| POST | `/api/support/ask` | The order's customer, restaurant or rider, or an admin | Done, see [AI support](#ai-support) |
| POST | `/api/eval/actors` | Anyone, only when `EVAL_ENABLED=true` | Done |
| GET | `/health` | Anyone | Done |
| GET | `/docs` | Anyone | Done |

## Live tracking

`GET /api/orders/:id/track` uses server-sent events (SSE), not a WebSocket. It needs the same `Bearer` token as the other endpoints:

```bash
curl -N -H "Authorization: Bearer <token>" https://tomato-live-production-27f9ec02.up.railway.app/api/orders/<order_id>/track
```

The current state arrives at once, then a new event for every status change and every move of the rider:

```
data: {"order_id": 1, "status": "PICKED_UP", "rider_id": 3, "rider_location": {"lat": 28.467, "lng": 77.035}, "eta_minutes": 7}
```

`rider_location` and `eta_minutes` are `null` until a rider accepts. Lines that start with `:` only keep the connection open. The stream closes after `DELIVERED` or `CANCELLED`.

## AI support

`POST /api/support/ask` answers questions such as "Where is my order?" and "Why is it late?":

```json
{"question": "Why is it late?", "order_id": 1}
```

`order_id` is optional. Without it, the customer's newest order is used. The reply looks like this:

```json
{"answer": "Your order 1 is ACCEPTED. The restaurant is taking longer than usual.", "order_id": 1, "status": "ACCEPTED", "delay_reason": "SLOW_KITCHEN"}
```

`status` and `delay_reason` always come from the database, never from the AI. If the AI fails, or its answer does not match the real status, the customer gets a plain answer built from the same data.

## Errors

Every error has the same shape:

```json
{"error": {"code": "CONFLICT", "message": "Cannot go from PLACED to READY"}}
```

| Status | Code |
| --- | --- |
| 401 | `UNAUTHORIZED` |
| 403 | `FORBIDDEN` |
| 404 | `NOT_FOUND` |
| 405 | `METHOD_NOT_ALLOWED` |
| 409 | `CONFLICT` |
| 422 | `INVALID_INPUT`. The message starts with the first field that is wrong |
| 429 | `TOO_MANY_REQUESTS`, see [Rate limits](#rate-limits) |
| 500 | `SERVER_ERROR` |

## Rate limits

| Endpoint | Limit |
| --- | --- |
| `POST /api/auth/login` | 10 a minute for each email |
| `POST /api/support/ask` | 10 a minute for each user |

Above the limit, the answer is a `429` with a `Retry-After` header. Other endpoints, including rider locations, are not limited.

## Feature status

| Requirement | Status | Notes |
| --- | --- | --- |
| M1 Auth and roles | Done | JWT login, four roles, input validation and [one error format](#errors) |
| M2 Order state machine, idempotency | Done | Only allowed changes go through. The same `Idempotency-Key` returns the same order |
| M3 Rider locations | Done | Stored in Redis GEO. Riders silent for 60 seconds go offline |
| M4 Dispatch | Done | Nearest free rider within 3 km, 30 seconds to accept, then the next rider |
| M5 Live tracking | Done | Server-sent events with the status, rider location and an ETA that updates |
| M6 Payments | Done | Signature checked, repeated events ignored, no ACCEPTED before payment |
| M7 AI support | Done | Answers from real order data through tool calls. Every answer is checked against the real status, and every reply has a delay reason |
| G1 Dispatch race tests | Done | [tests/test_dispatch.py](tests/test_dispatch.py) |
| G2 Simulator | Done | 200 orders and 100 moving riders, see [Simulator](#simulator) |
| Bonus: rate limiting | Done | See [Rate limits](#rate-limits) |
| Bonus: batching, surge-aware assignment | Not built | |

## Setup

### With Docker

```bash
cp .env.example .env     # then fill in the values
docker compose up --build
docker compose exec api python -m scripts.seed   # adds the test users, in a second terminal
```

This starts Postgres and Redis, runs the migrations once, then starts the API on
http://localhost:8000 and the worker.

### Without Docker

Needs Postgres and Redis already running.

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill in the values
alembic upgrade head
python -m scripts.seed          # adds the test users
uvicorn app.main:app --reload   # API
python -m worker.main           # worker, in a second terminal
```

### Tests

```bash
docker compose up -d postgres redis   # most tests are skipped without them
pytest
```

### Sending a test payment

```bash
python -m scripts.send_payment <order_id> <amount>
```

It pays on `http://localhost:8000`. Set `API_URL` to use another server.

## Environment variables

Copy [.env.example](.env.example) to `.env`. Never commit `.env`.

| Variable | What it is for |
| --- | --- |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_HOST`, `POSTGRES_PORT` | The Postgres connection, in parts |
| `DATABASE_URL` | Optional full Postgres URL. If set, it is used instead of the parts above |
| `REDIS_URL` | The Redis connection. The API and the worker must use the same one |
| `JWT_SECRET` | Required. Signs login tokens. Use a long random text |
| `PAYMENT_WEBHOOK_SECRET` | Required. Checks payment signatures |
| `PAYMENT_AMOUNT_DIVISOR` | `1` if the provider sends rupees, `100` if it sends paise |
| `EVAL_ENABLED` | `true` turns on `POST /api/eval/actors` |
| `AI_API_KEY`, `AI_MODEL` | A Google Gemini key and model name, for AI support. Without a key, customers get plain answers |
| `WORKER_POLL_SECONDS` | How often the worker looks for new jobs. Default `0.5` |
| `MAX_DELIVERY_KM` | Longest delivery distance from the restaurant. Default `10` |

## Simulator

100 moving riders and up to 300 orders, all through the real API:

| Check | Live link, 300 orders | My laptop, 200 orders |
| --- | --- | --- |
| Delivered | 300 of 300, in 119 seconds | 200 of 200, in 31 seconds |
| Orders given to two riders | 0 | 0 |
| Riders over capacity | 0 | 0 |
| Unexpected errors | 0 | 0 |

The laptop run used one worker. To run it yourself, start the API and a worker with `EVAL_ENABLED=true`, then:

```bash
python -m scripts.simulate        # 200 orders
python -m scripts.simulate 300    # or any other number
```

Set `API_URL` to test another server.

## Deployment

Runs on Railway as four services: the API, the worker, Postgres and Redis. The API and the worker use the same [Dockerfile](Dockerfile) and the same variables. The worker's start command is `python -m worker.main`.

## AI usage log

I used Claude Code to set up the project skeleton, review and test my code, write tests, and help with the docs and deployment. I wrote the core logic myself.

The full log, with what I asked for, what the AI did and how it was checked, is in [docs/ai-usage-logs.md](docs/ai-usage-logs.md).
