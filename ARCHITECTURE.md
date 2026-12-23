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

TODO
