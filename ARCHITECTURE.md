# Architecture

> Outline. Filled in as the project is built.

## Diagram

TODO: client → api → postgres / redis; api → Jobs table → worker; rider pings → redis → tracking stream.

## Processes

- **api** (FastAPI): HTTP endpoints, the tracking stream, and OpenAPI docs at `/docs`.
- **worker** (plain Python loop, `python -m worker.main`): claims jobs from the `jobs` table with
  `FOR UPDATE SKIP LOCKED` and runs dispatch. Dispatch never runs inside an HTTP request.
- **postgres**: source of truth for users, orders, offers, payments, jobs, events.
- **redis** (AOF on): TODO, rider locations and live updates.

## Modules

| Module | Responsibility |
| --- | --- |
| auth | TODO |
| orders | TODO |
| payments | TODO |
| riders | TODO |
| dispatch | TODO |
| tracking | TODO |
| support | TODO |
| eval | TODO |

## Data model

Source: [docs/schema.dbml](docs/schema.dbml), diagram: [docs/tomato-live.png](docs/tomato-live.png). TODO: table-by-table notes and the key constraints.

## Key flows

TODO: order lifecycle, payment webhook, dispatch and offer timeout, rider accept, tracking.

## Concurrency: preventing double assignment

TODO

## Late accept (after the 30-second timeout)

TODO

## How location writes scale

TODO

## Trade-offs

### 1. Storing money: exact decimal instead of whole-number paise

**Decision:** `orders.total` and `payments.amount` are `NUMERIC(10, 2)`, in rupees.

| Option | Verdict |
| --- | --- |
| Float | Rejected: can't store many decimals exactly, so totals drift. |
| Integer paise | Exact, but every amount must be converted. |
| Decimal | Chosen: exact, and stores amounts like 499.99 as they are. |

**The unit problem:** the brief doesn't say if the webhook sends rupees or paise.
`PAYMENT_AMOUNT_DIVISOR` (1 or 100) converts it to rupees, and only an exact
match with the order total marks the order paid. A mismatch is recorded in
`order_events` as `AMOUNT_MISMATCH`, and the order stays unpaid. We never
accept both units: 500 could mean ₹500 or ₹5, so guessing could let an
underpaid order through.

**Cost:** code must use Python `Decimal`, never `float`, and the divisor must
match the provider's unit.