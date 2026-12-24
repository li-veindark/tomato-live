# Architecture

Tomato Live assigns food orders to nearby riders and lets customers track them live.
It is built with **FastAPI, Postgres and Redis**, plus a background worker for dispatch.

**Contents:**
[System overview](#1-system-overview) ·
[Key guarantees](#2-key-guarantees) ·
[Data model](#3-data-model) ·
[Key flows](#4-key-flows) ·
[Trade-offs](#5-trade-offs) ·
[Module status](#6-module-status)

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

## 2. Key guarantees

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

## 3. Data model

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

## 4. Key flows

### Login

![Login flow](docs/login.png)

All four roles share one login. The role always comes from the database, never from the request.

### Place an order

![Place order flow](docs/place-order.png)

- A retry with the same key and body returns the first order.
- The same key with a different body returns a `409`.
- If two retries arrive together, the unique index stops the second one.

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

_In progress._ Signature check, then timestamp check, then event ID check, then exact amount match.

### Dispatch and offers

_In progress._

### Live tracking

_In progress._

---

## 5. Trade-offs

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

## 6. Module status

| Module | Job | Status |
| --- | --- | --- |
| `auth` | Login, tokens, role checks | Done |
| `orders` | Orders and their states | In progress |
| `payments` | Payment webhook | Not started |
| `riders` | Location pings, offers | Not started |
| `dispatch` | Finding riders, accepting offers | Not started |
| `tracking` | Live stream and ETA | Not started |
| `support` | AI answers, delay reasons | Not started |
| `eval` | Test users for the judges | Not started |