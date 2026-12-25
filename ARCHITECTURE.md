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

Paths are exactly as in the brief. Every endpoint except login, the payment webhook and
`/health` needs a `Bearer` token from login.

| Method | Path | Who | Status |
| --- | --- | --- | --- |
| `POST` | `/api/auth/login` | Anyone | Done |
| `GET` | `/api/auth/me` | Any logged-in user | Done |
| `POST` | `/api/orders` | Customer | Done |
| `GET` | `/api/orders/{id}` | The order's customer, restaurant or rider, or an admin | Done |
| `POST` | `/api/orders/{id}/status` | Depends on the change | Not started (`501`) |
| `POST` | `/api/payments/webhook` | Payment provider (signed) | Done |
| `GET` | `/api/orders/{id}/track` | The order's customer | Not started (`501`) |
| `POST` | `/api/riders/{id}/location` | Rider | Not started (`501`) |
| `GET` | `/api/riders/{id}/offers` | Rider (also a test hook for the judges) | Not started (`501`) |
| `POST` | `/api/riders/{id}/offers/{offerId}/accept` | Rider | Not started (`501`) |
| `POST` | `/api/support/ask` | Customer | Not started (`501`) |
| `POST` | `/api/eval/actors` | Judges (test hook) | Not started (`501`) |
| `GET` | `/health` | Anyone | Done |

**Status codes used so far:**

| Code | Meaning |
| --- | --- |
| `401` | No token, a bad or expired token, a wrong password, or a bad webhook signature |
| `403` | Logged in, but the wrong role, or not your order |
| `404` | The restaurant or order does not exist |
| `409` | The restaurant is closed, or the idempotency key was reused with a different body |
| `422` | The request body is invalid, or the address is too far to deliver to |

---

## 3. Key guarantees

### No double assignment

_In progress._

| Risk | Protection |
| --- | --- |
| Two live offers for one order | Partial unique index on `offers(order_id)` where status is `PENDING` |
| Two riders accept the same order | The order row is locked, then checked for an existing rider |
| One rider goes over capacity | The rider row is locked before counting their active orders |
| Two workers take the same job | `FOR UPDATE SKIP LOCKED` |

### Late accept, after the 30-second timeout

_In progress._ Every offer has an `expires_at` time. The accept request checks it against the
database clock, so a late accept gets a `409` even if the worker has not expired the offer yet.

### How location writes scale

_In progress._ Each ping overwrites the rider's last position in Redis and is not written to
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

### Dispatch and offers

_In progress._

### Live tracking

_In progress._

---

## 6. Trade-offs

| # | Decision | Instead of | What we give up |
| --- | --- | --- | --- |
| 1 | Exact decimal for money | Float, integer paise | Code must always use `Decimal` |
| 2 | Postgres | MySQL | _Your words_ |
| 3 | Jobs table in Postgres | Celery | _Your words_ |
| 4 | Total comes from the request | Calculating it from a menu | _Your words_ |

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
| `orders` | Orders and their states | In progress: placing and viewing done; status changes not started |
| `payments` | Payment webhook | Done |
| `riders` | Location pings, offers | Not started |
| `dispatch` | Finding riders, accepting offers | Not started |
| `tracking` | Live stream and ETA | Not started |
| `support` | AI answers, delay reasons | Not started |
| `eval` | Test users for the judges | Not started |