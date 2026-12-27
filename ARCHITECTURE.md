# Architecture

Tomato Live assigns food orders to nearby riders and lets customers track them live.
It is built with **FastAPI, Postgres and Redis**, plus a background worker for dispatch.

**Contents:**
[System overview](#1-system-overview) ·
[API](#2-api) ·
[Key guarantees](#3-key-guarantees) ·
[Data model](#4-data-model) ·
[Key flows](#5-key-flows) ·
[Trade-offs](#6-trade-offs) ·
[Module status](#7-module-status)

---

## 1. System overview

![System overview](docs/architecture.png)

| Part | Job |
| --- | --- |
| **API** (FastAPI) | Handles every request and the live tracking stream. Docs at `/docs`. |
| **Worker** (`python -m worker.main`) | Takes jobs from Postgres and finds riders. |
| **Postgres** | Holds everything that must not be lost: users, orders, offers, payments, jobs, events. |
| **Redis** (AOF on) | Holds rider locations and live updates, which change every few seconds. |

**The API and the worker never call each other.** The API saves a job in Postgres, and the
worker picks it up. This keeps dispatch out of the HTTP request.

---

## 2. API

Paths are exactly as in the brief. Every endpoint except login, the payment webhook,
`/api/eval/actors` and `/health` needs a `Bearer` token from login.

| Method | Path | Who | Status |
| --- | --- | --- | --- |
| `POST` | `/api/auth/login` | Anyone | Done |
| `GET` | `/api/auth/me` | Any logged-in user | Done |
| `POST` | `/api/orders` | Customer | Done |
| `GET` | `/api/orders/{id}` | The order's customer, restaurant or rider, or an admin | Done |
| `POST` | `/api/orders/{id}/status` | Depends on the change, see [Order states](#order-states) | Done |
| `POST` | `/api/payments/webhook` | Payment provider (signed) | Done |
| `GET` | `/api/orders/{id}/track` | The order's customer, restaurant or rider, or an admin | Done (SSE) |
| `POST` | `/api/riders/{id}/location` | That rider | Done |
| `GET` | `/api/riders/{id}/offers` | That rider (also a test hook for the judges) | Done |
| `POST` | `/api/riders/{id}/offers/{offerId}/accept` | That rider | Done |
| `POST` | `/api/support/ask` | The order's customer, restaurant or rider, or an admin | Done |
| `POST` | `/api/eval/actors` | Judges (test hook), only when `EVAL_ENABLED` is true | Done |
| `GET` | `/health` | Anyone | Done |

**Status codes used so far:**

| Code | Meaning |
| --- | --- |
| `401` | No token, a bad or expired token, a wrong password, or a bad webhook signature |
| `403` | Logged in, but the wrong role, not your order, or not your rider account |
| `404` | The restaurant, order or offer does not exist, or `/api/eval/actors` is turned off |
| `409` | The restaurant is closed, the idempotency key was reused with a different body, the status change is not allowed, the order is not paid yet, or the offer can no longer be accepted |
| `422` | The request body is invalid, or the address is too far to deliver to |
| `429` | Too many logins or support questions, see [Rate limits](#rate-limits) |

**Every error has the same shape**, set in one place (`app/errors.py`):

```json
{"error": {"code": "INVALID_INPUT", "message": "body.total: Input should be greater than 0"}}
```

- `code` depends only on the status code, so an app can check it safely. `message` is for people.
- For invalid input, the message names the first field that is wrong.
- A crash gives a `500` with "Something went wrong". The details go to the server log, never to the caller.

Tested in `tests/test_errors.py`.

### Rate limits

Two endpoints are limited: login (10 a minute for each email) slows down password guessing, and
support questions (10 a minute for each user) protect the AI quota.

- Each user or email has a counter in Redis for the current minute. `INCR` adds one and returns the
  new count in one step, so parallel requests are all counted, even with several API processes.
- Old counters delete themselves after 2 minutes.
- Limits are per user or email, **not per IP address**, because many riders can share one network.
- If Redis is down, requests are let through. No limit is better than nobody being able to log in.

**What we give up:** counts start again at each full minute, so someone can send 10 requests just
before it and 10 just after. Failed logins also count against the real owner of the email, so
someone else can block their login for up to a minute.

Tested in `tests/test_rate_limit.py`.

---

## 3. Key guarantees

### No double assignment

| Risk | Protection |
| --- | --- |
| Two live offers for one order | Partial unique index on `offers(order_id)` where status is `PENDING` |
| Two riders accept the same order | The order row is locked, then checked for an existing rider. An order also has only one open offer at a time |
| One rider goes over capacity | The rider row is locked before counting, both when offering and when accepting |
| Two workers take the same job | `FOR UPDATE SKIP LOCKED` |

Dispatch and accept both lock the **order first, then the rider**, so they can't deadlock
by waiting for each other.

### Late accept, after the 30-second timeout

Every offer has an `expires_at` time. The accept request checks it against the
database clock, so a late accept gets a `409` even if the worker has not expired the offer yet.

### How location writes scale

Each ping overwrites the rider's last position in Redis and is not written to
Postgres. 100 riders sending a ping every 5 seconds is only 20 pings per second.

---

## 4. Data model

![Database schema](docs/tomato-live.png)

Source: [docs/schema.dbml](docs/schema.dbml)

| Table | Holds | Important rule |
| --- | --- | --- |
| `users` | Login details and role | Email is unique |
| `riders` | Capacity, online status | One row per rider user |
| `restaurants` | Location, open or closed | One row per restaurant user |
| `orders` | The order and its current status | `(customer_id, idempotency_key)` is unique |
| `offers` | Which rider was offered which order | One `PENDING` offer per order |
| `payments` | Payment events | `event_id` is unique |
| `jobs` | Work waiting for the worker | Indexed on `(status, run_at)` |
| `order_events` | History of each order | Rows are only added |

---

## 5. Key flows

### Login

![Login flow](docs/login.png)

All four roles share one login. The role always comes from the database, never from the request.

- Passwords are hashed with `pwdlib` (its recommended algorithm, Argon2).
- The token is a JWT signed with HS256. It holds the user ID (`sub`) and role, and expires after 24 hours.
- On every request, the user is loaded again from the ID in the token. A user who has been deleted gets a `401`.
- A wrong password and an unknown email give the same `401` message, so nobody can find out which emails exist.
- `GET /api/auth/me` returns the logged-in user's ID, name and role.

### Place an order

![Place order flow](docs/place-order.png)

The request needs an `Idempotency-Key` header. Before saving, the API checks that:

1. the restaurant exists (otherwise `404`),
2. the restaurant is open (otherwise `409`),
3. the address is no more than `MAX_DELIVERY_KM` (default 10 km) away in a straight line (otherwise `422`).

The order and its first `PLACED` event are saved in one transaction.

- A retry with the same key and body returns the first order.
- The same key with a different body returns a `409`.
- If two retries arrive together, the unique index stops the second one, and it returns the first order.

`GET /api/orders/{id}` shows an order only to its customer, restaurant or rider, or to an admin.
Anyone else gets a `403`.

### Order states

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED: restaurant accepts, only if paid
    ACCEPTED --> READY: food is ready
    READY --> PICKED_UP: assigned rider
    PICKED_UP --> DELIVERED: assigned rider
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    READY --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```

`POST /api/orders/{id}/status` with `{"status": "<new status>"}` makes one move. Only these are allowed:

| From | To | Who |
| --- | --- | --- |
| `PLACED` | `ACCEPTED` | Restaurant, only if the order is paid |
| `ACCEPTED` | `READY` | Restaurant |
| `READY` | `PICKED_UP` | The assigned rider |
| `PICKED_UP` | `DELIVERED` | The assigned rider |
| `PLACED` | `CANCELLED` | Customer, restaurant or admin |
| `ACCEPTED` | `CANCELLED` | Restaurant or admin |
| `READY` | `CANCELLED` | Admin |

The API locks the order row (`FOR UPDATE`), then checks in this order:

1. the order exists (otherwise `404`),
2. the user is part of this order, or an admin (otherwise `403`),
3. the move is in the table (otherwise `409`),
4. the user's role may make it (otherwise `403`),
5. the order is paid, if it is moving to `ACCEPTED` (otherwise `409`).

These are saved in one transaction with the new status:

- **Every change:** an `order_events` row with the old status, the new status and the role.
- **`READY`:** a `DISPATCH` job for the worker. No rider is searched for inside the request.
- **`CANCELLED`:** the pending offer, if any, becomes `EXPIRED`. If the order was paid, a
  `REFUND_NEEDED` event is added.

Because of the lock, two changes sent together run one after the other. The second one sees the
new status, so it is refused if the move is no longer allowed.

Tested in `tests/test_order_status.py` against a real Postgres: every combination of old status,
new status and role, plus parallel requests.

### Payment webhook

The provider signs each webhook with the header `X-Signature: t=<unix time>,v1=<hmac>`. The
HMAC is SHA-256 of `t + "." + raw body`, using `PAYMENT_WEBHOOK_SECRET`.

1. **Signature and age.** The signature is checked on the raw bytes, before the JSON is parsed,
   using a constant-time compare. A missing or wrong signature, or a timestamp more than
   5 minutes from now, gets a `401`. That stops someone resending an old webhook.
2. **Body.** The JSON is checked only after the signature passes. A bad body gets a `422`.
3. **Event ID.** If the `event_id` has been seen before, the API returns `duplicate` and does nothing.
   If two copies arrive at the same moment, the unique index on `payments.event_id` stops the second.
4. **Lock the order.** The order row is locked (`FOR UPDATE`), so it can't be cancelled midway.
   An unknown order gets a `404`.
5. **Decide.** The amount is divided by `PAYMENT_AMOUNT_DIVISOR`, then:

| Case | Result | Order |
| --- | --- | --- |
| Type is not `payment.succeeded` | `payment_not_successful` | Unchanged |
| Amount is not exactly the order total | `amount_mismatch` | Stays unpaid |
| The order is cancelled or already paid | `refund_needed` | Unchanged |
| Otherwise | `paid` | `paid_at` is set |

The payment row and an `order_events` row with the result are saved in one transaction. Every
webhook that passes the signature check gets a `200` with `{"status": "<result>"}`. That way
the provider does not keep retrying events we have already recorded.

Tested with `scripts/send_payment.py`, which signs requests the same way the provider does.

### Rider locations

`POST /api/riders/{id}/location` with `{"lat", "lng"}` saves a ping. A rider can only send their
own location (otherwise `403`). Latitude must be between -85 and 85, because Redis GEO does not
accept places closer to the poles (otherwise `422`).

Each ping writes two Redis keys:

| Key | Type | Holds |
| --- | --- | --- |
| `location` | GEO set | Each rider's last position |
| `last_seen` | Sorted set | The time of each rider's last ping |

`find_nearby_riders(lat, lng, radius_km)` searches `location`, nearest first, and leaves out
anyone whose last ping is more than 60 seconds old. So a silent rider goes offline without a
clean-up job, and the next ping brings them back.

Tested in `tests/test_riders.py` against a real Redis and Postgres.

### Dispatch and offers

The worker takes one due job at a time from the `jobs` table. Several workers can run together.

**`DISPATCH` job**, added when an order becomes `READY`:

1. Lock the order. Stop if it is no longer `READY`, or already has a rider or an open offer.
2. Find online riders within 3 km of the restaurant.
3. Sort them: fewest offers for this order first, then nearest. So a late offer moves on to the
   next rider, and riders take turns if nobody accepts.
4. Take the first rider with a free place. Active orders (`READY` or `PICKED_UP`) and open
   offers both count towards `capacity`. A rider locked by another worker is skipped.
5. Save the offer (30 seconds) together with an `OFFER_TIMEOUT` job for when it ends.

If no rider is free, the job runs again 2 seconds later.

**`OFFER_TIMEOUT` job:** if the offer is still open, it becomes `EXPIRED` and a new `DISPATCH`
job is added. If it was accepted or cancelled, nothing happens.

**Accept**, `POST /api/riders/{id}/offers/{offerId}/accept`:

1. The offer must exist and belong to this rider (otherwise `404`).
2. Lock the order, then the rider, and read the offer again.
3. If it is already accepted, return the same order, so a retry is safe.
4. The offer must be open and on time, the order `READY` with no rider, and the rider below
   capacity (otherwise `409`).
5. Mark the offer `ACCEPTED`, set the order's `rider_id` and add an `OFFER_ACCEPTED` event, in
   one transaction.

`GET /api/riders/{id}/offers` lists only that rider's open offers that are still on time.

**Errors:** a job that fails is tried again after 2 seconds, and marked `FAILED` after 5 tries.
The work runs inside a savepoint, so an error undoes the half-done work but keeps the job locked
until the failed try is counted. Otherwise another worker could take the job in between.

Tested in `tests/test_dispatch.py` against a real Postgres and Redis, including parallel workers,
parallel accepts, and accept against cancel.

`python -m scripts.simulate` tests the same rules from outside, through the real API: 100 moving
riders and 200 orders. It fails if an order goes to two riders, a rider goes over capacity, an
order is not delivered, or any request gives an unexpected error.

### Test users for the judges

`POST /api/eval/actors` creates riders, restaurants and customers, and returns their IDs and
tokens. It works only when `EVAL_ENABLED` is true, and is a `404` otherwise.

- Restaurants and riders are placed at random within about 1 km of `near`.
- Each new rider's location is saved as a ping, so they are online for the first 60 seconds.
  After that they need to send their own pings.

Tested in `tests/test_eval.py`.

### Live tracking

`GET /api/orders/{id}/track` is a stream of server-sent events (SSE). Only the order's customer,
restaurant or rider, or an admin, can open it (otherwise `403`).

```mermaid
sequenceDiagram
    participant C as Customer
    participant A as API
    participant R as Redis channel order:{id}
    participant D as Rider
    C->>A: GET /track
    A->>R: subscribe
    A-->>C: where the order is now
    D->>A: location ping
    A->>R: publish the update
    R-->>A: update
    A-->>C: new place and ETA
```

Each event is one line of JSON:

```
data: {"order_id": 1, "status": "PICKED_UP", "rider_id": 3, "rider_location": {"lat": 28.467, "lng": 77.035}, "eta_minutes": 7}
```

**What sends an update:** every status change, an accepted offer, and every ping from the
assigned rider while the order is `READY` or `PICKED_UP`.

- The API subscribes **before** it reads the current state, so a change in between is not lost.
- The stream closes after `DELIVERED` or `CANCELLED`.
- If nothing happens for 15 seconds, a comment line keeps the connection open.
- An open stream does not hold a Postgres connection. It holds one Redis connection, up to
  1000 for each API process.
- Updates go through Redis, so the customer and the rider can be connected to different API processes.
- If Redis is down, status changes and accepts are still saved. Only the live update is missed.

**ETA** is the straight-line distance at 20 km/h, rounded up, and at least 1 minute:

| Status | Distance |
| --- | --- |
| `READY`, with a rider | Rider to restaurant, then restaurant to customer |
| `PICKED_UP` | Rider to customer |
| Any other, or no rider location | No ETA (`null`) |

Tested in `tests/test_tracking.py` against a real Postgres and Redis.

### AI support

`POST /api/support/ask` takes a `question` and an optional `order_id`. Without an ID it uses the
caller's newest order as a customer. Someone else's order gets a `403` before the AI is asked.

1. **Load the facts** from the database: the status, rider location, ETA, history and delay reason.
2. **Release the database connection.** The AI takes seconds, and the pool is small.
3. **Ask Gemini.** It must call a tool before it can answer:

   | Tool | Returns |
   | --- | --- |
   | `get_order` | Status, rider location, ETA and delay reason |
   | `get_order_timeline` | Everything that has happened to the order, with times |

   The tools take no input, so the AI cannot ask for a different order.
4. **Check the answer.** It must contain the real status, and no other status name in capitals.
   Otherwise the customer gets a plain answer built from the same facts.

The plain answer is also used if there is no API key, or the AI fails, is too slow or hits its
rate limit. A failed call is not repeated. `status` and `delay_reason` in the reply never come
from the AI.

**What this does not catch:** an answer with the right status but a wrong detail, such as a wrong
time. The AI's instructions tell it to use only the facts from the tools.

**Delay reasons** are fixed rules, not AI. The time counts from the start of the current stage:

| Reason | When |
| --- | --- |
| `WAITING_FOR_PAYMENT` | `PLACED` and not paid |
| `RESTAURANT_NOT_RESPONDING` | Paid, but not accepted for more than 5 minutes |
| `SLOW_KITCHEN` | `ACCEPTED` for more than 20 minutes |
| `NO_RIDER_AVAILABLE` | `READY` for more than 2 minutes with no rider |
| `RIDER_LATE_TO_PICKUP` | A rider accepted more than 10 minutes ago, but has not picked up |
| `RIDER_DELAYED` | `PICKED_UP` for more than 30 minutes |
| `ORDER_FINISHED` | `DELIVERED` or `CANCELLED` |
| `ON_TIME` | Anything else |

Tested in `tests/test_support.py` with a fake AI, so the tests never call Gemini.

---

## 6. Trade-offs

| # | Decision | Instead of | What we give up |
| --- | --- | --- | --- |
| 1 | Exact decimal for money | Float, integer paise | Code must always use `Decimal` |
| 2 | Postgres | MySQL | I had more experience with MySQL |
| 3 | Jobs table in Postgres | Celery | Up to 0.5 s of delay, and no ready-made dashboard |
| 4 | Total comes from the request | Calculating it from a menu | We trust the client's price |
| 5 | Rider locations only in Redis | Saving every ping in Postgres | No history of where riders have been |
| 6 | ETA from straight-line distance at 20 km/h | A maps service | Ignores roads and traffic |
| 7 | Code picks the delay reason and checks the AI | Trusting the AI's answer | Answers sound less natural at times |
| 8 | If Redis is down, logins are not limited | Blocking every login | No protection until Redis is back |

**2. Postgres instead of MySQL.** An order can have many old offers but only one open one. A
partial unique index makes the database enforce that, even if our code has a bug. MySQL has no
partial indexes, so we would need a workaround.

**3. Jobs table instead of Celery.** The new status and the dispatch job are saved in one
transaction, so an order can never be READY without a job. With Celery, the job goes to a
separate system, and one save could succeed while the other fails. `SKIP LOCKED` lets several
workers share the table safely.

**4. Total from the request.** The brief has no menu, so there are no prices to add up. A real
system must calculate the total itself.

**5. Locations only in Redis.** A position is out of date after 5 seconds, so losing it costs
little: the next ping replaces it. Redis also saves to disk (AOF).
<details>
<summary><b>1. Money: exact decimal instead of whole-number paise</b></summary>

**Decision:** `orders.total` and `payments.amount` are `NUMERIC(10, 2)`.

| Option | Verdict |
| --- | --- |
| Float | Rejected: can't store many decimals exactly, so totals drift |
| Integer paise | Exact, but every amount must be converted |
| **Decimal** | **Chosen:** exact, and stores amounts like 499.99 as they are |

**The unit problem:** the brief doesn't say if the webhook sends rupees or paise. The amount is
divided by `PAYMENT_AMOUNT_DIVISOR` (1 or 100), and only an exact match with the order total
marks the order as paid. A mismatch is recorded as `AMOUNT_MISMATCH`, and the order stays unpaid.

We never accept both units. 500 could mean ₹500 or ₹5, so guessing could let an underpaid
order through.

</details>

---

## 7. Module status

| Module | Job | Status |
| --- | --- | --- |
| `auth` | Login, `/me`, tokens, role checks | Done |
| `orders` | Orders and their states | Done |
| `payments` | Payment webhook | Done |
| `riders` | Location pings, nearby search, offers list | Done |
| `dispatch` | Finding riders, accepting offers | Done |
| `tracking` | Live stream and ETA | Done |
| `support` | AI answers, delay reasons | Done |
| `eval` | Test users for the judges | Done |