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
docker compose up -d postgres redis   # most tests are skipped without them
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

All entries are Claude Code (in VS Code) unless the Tool column says otherwise. "AI ran" means Claude Code ran the check and I read the output.

| # | Date | Tool | What I asked for | What the AI did / what I kept or changed | How it was checked |
| --- | --- | --- | --- | --- | --- |
| 1 | 2026-12-22 | Claude Code | A plan for the skeleton before any files, from the brief. | Brief wasn't attached yet; it searched my Notion for it (found nothing relevant) and showed a folder plan. No files created. | I read the plan before any files were made. |
| 2 | 2026-12-22 | Claude Code | Read and explain `BRIEF.md`, change nothing. | Listed the 11 required endpoints by module, env vars needed, and open questions: cancellation rules, payment vs ACCEPTED, "tool names", commits across 5 days. | AI listed paths straight from the brief's tables. |
| 3 | 2026-12-23 | Claude Code | Skeleton: 8 modules, Docker Compose (api, worker, postgres, redis with AOF), env config, Alembic, `/health`, one test, README and ARCHITECTURE outlines, plus models and migration 0001 from my schema v1. No core logic. | Wrote the wiring; every endpoint returns 501 with a TODO. Added a one-shot `migrate` Compose service. Flagged issues in my schema v1 (typos, missing FKs, nullable columns, no time zone). | AI ran `pytest`, called all 10 endpoints (501, not 404), compared models with the migration's SQL. |
| 4 | 2026-12-23 | Claude Code | Follow my updated `docs/schema.dbml` (v2). | Rewrote models and migration 0001 to match v2 (lowercase names, NOT NULL, defaults, timestamptz, FKs, jobs index). Left the one-pending-offer index as a TODO for me. | AI compared models with migration SQL: identical. |
| 5 | 2026-12-23 | Claude Code | Review my one-pending-offer partial index. | I wrote the index. Review round 1 found: `text` not imported (crash), index missing from the migration. Round 2 found: `Text` used instead of `text`, `drop_index` placed in `upgrade()`. I fixed all four myself. | AI built the index SQL and printed migration upgrade and downgrade SQL after each of my fixes. |
| 6 | 2026-12-23 | Claude Code | Add a test that imports the models. | Added `tests/test_models.py`: imports models and builds Postgres SQL for every table and index. | Put each of my two earlier bugs back in a scratch copy: the test failed on both. |
| 7 | 2026-12-23 | Claude Code | Help with `git remote set-url` error. | Explained the remote didn't exist yet: use `git remote add origin`. I ran the git commands myself. | `git remote -v`. |
| 8 | 2026-12-23 | Claude Code | Money as `Numeric(10, 2)` with `PAYMENT_AMOUNT_DIVISOR`. | My plan. AI changed column types (schema, models, migration) and added the setting; left the amount check as a TODO for me. Flagged: `Decimal` becomes a JSON string, and floats break exact matching. TODO(me): note who first raised the paise question. | Migration SQL shows `NUMERIC(10, 2)`; setting rejects 0. |
| 9 | 2026-12-23 | Claude Code | Summarise my money trade-off for ARCHITECTURE.md. | I wrote the trade-off; AI summarised it and corrected two claims ("no converting" contradicted the divisor; dropped the speed point). | AI checked the text against `config.py`. |
| 10 | 2026-12-23 | Claude Code | First Docker run. | Build worked; migration failed because my Postgres password contains `@` and Compose pasted it raw into the URL. AI fixed it by building the URL from the `POSTGRES_*` parts. | In containers: `/health`, `/docs`, worker log, tables, indexes, enums, Redis AOF, migration down and up; my partial index rejected a second PENDING offer on real Postgres. |
| 11 | 2026-12-23 | Claude Code | Rebuild after I changed the Postgres password. | Checked the database had 0 rows, deleted only the Postgres volume, rebuilt. | Correct password accepted and wrong one rejected from the api container; connected from my PC after I emptied `DATABASE_URL`. |
| 12 | 2026-12-23 | Claude Code | How to view the database (Studio 3T?). | Explained Studio 3T is for MongoDB; gave `psql`, VS Code extension and pgAdmin/DBeaver options. | n/a |
| 13 | 2026-12-24 | Claude Code | Keep this log complete from the start of the project. | Rewrote this table from the full session. | TODO(me): review each row. |
| 14 | 2026-12-24 | Claude Code | Review my auth code (`security.py`, `router.py`, `dependencies.py`) and suggest tests for `create_token`/`decode_token`. | Found: `JWT_SECRET` undefined, `from db` imports, `"expiry"` instead of `"exp"`, `jwt.encode` in `decode_token`. I fixed them and wrote `tests/test_security.py` from its suggested code. | I ran `pytest`. |
| 15 | 2026-12-24 | Claude Code | Fix `No module named 'app'` in pytest; start `docs/error.log` for all errors so far. | Added `pytest.ini` (`pythonpath = .`). Wrote `docs/error.log`, with 2026-12-23 entries taken from this table. Found `algorithm=` (should be `algorithms=[...]`) in my `decode_token`; left it for me to fix. | AI ran `pytest`: collection works; 3 pass, 2 fail on the `algorithms` bug. |
| 16 | 2026-12-24 | Claude Code | Check `.env` values load correctly; explain `InsecureKeyLengthWarning` in pytest. | Loaded `Settings()` with secrets masked: all 12 keys load from `.env`. Traced the warning to the 15-byte test key in `tests/conftest.py` (env vars beat `.env`) and changed it to 38 bytes. Noted `.env` is looked up from the current folder. | AI ran `pytest`: 5 pass, key-length warning gone. |
| 17 | 2026-12-25 | Claude Code | Test the payment webhook end to end with `scripts/send_payment.py`. | Placed order 1 (total 250) as the seeded customer, sent `evt_1` twice, then tried edge cases. Noted `OrderOut` has no `paid_at` and that `migrations/` is deleted in the working tree. No code changed. | AI ran it: `paid`, then `duplicate`; `paid_at` set in the DB; wrong amount `amount_mismatch`, unknown order 404, new event on a paid order `refund_needed`, bad or missing signature 401. |
| 18 | 2026-12-25 | Claude Code | Restore the deleted `migrations/` folder. | Ran `git restore migrations/` (brings back `env.py`, `script.py.mako`, `0001_initial_schema.py`). | AI ran `alembic heads`/`current`/`check`: DB at `0001 (head)`, no drift from the models. |
| 19 | 2026-12-25 | Claude Code | Update `ARCHITECTURE.md` to match the current API. | Added an API section (every endpoint, who can call it, done or `501`, status codes). Filled in the login, place-order and payment-webhook flows from the code. Updated module status (`payments` done, `orders` partly done). | AI checked each claim against the code. Not yet reviewed by me. The _Your words_ rows in Trade-offs are left for me. |
| 20 | 2026-12-26 | Claude Code | Test my `POST /api/orders/{id}/status` endpoint. | I wrote the endpoint. AI wrote a throwaway test script (not in the repo) and changed no app code. Found two bugs, left for me to fix: the path uses `{id}` but the argument is `order_id`, so every normal call gets 422; the history saves the new status as `from`. Logged both in `docs/error.log`, and marked the old `algorithms` entry fixed. | AI ran it on a live server with a temporary Postgres database. With `order_id` also sent in the query to get past the first bug: all 144 from/to/role combinations, payment check, job, offer expiry, refund note and parallel requests passed. `pytest`: 5 pass. |
| 21 | 2026-12-26 | Claude Code | Retest the status endpoint after I fixed both bugs from row 20. | I made the fixes. The path bug is fixed. The history fix caused a new bug: `old_status` is an enum, not text, so every legal change returns 500. AI changed no app code; it left the fix (`old_status.value`) to me and updated `docs/error.log`. | AI ran the live tests through the normal URL: all 10 legal changes gave 500, rejections were correct. With `.value` added in a scratch copy, every check passed. `pytest`: 5 pass. |
| 22 | 2026-12-26 | Claude Code | Retest the status endpoint after I added `.value`. | I made the fix on `old_status` (correct), but `.value` was also added to `order.status = new_status`, which is read-only, so every legal change still returned 500. AI changed no app code; it left the fix to me and updated `docs/error.log`. | AI ran the live tests: all 10 legal changes gave 500, rejections were correct. With line 138 corrected in a scratch copy, every check passed. `pytest`: 5 pass. |
| 23 | 2026-12-26 | Claude Code | Retest the status endpoint after I fixed line 138. | I made the fix. No bugs found this time. AI changed no app code and marked the last entry in `docs/error.log` fixed. | AI ran the live tests on my real code through the normal URL: all 144 from/to/role combinations, access, input, payment, dispatch job, offer expiry, refund note, history and parallel requests passed, with no server errors. `pytest`: 5 pass. |
| 24 | 2026-12-26 | Claude Code | Add tests for the status endpoint and update `ARCHITECTURE.md`. | AI wrote `tests/test_order_status.py` (162 tests, using a temporary Postgres database; skipped if Postgres is not running) and the status-change part of `ARCHITECTURE.md`. No app code changed. TODO(me): read both. | AI ran `pytest`: 167 pass. It put my three earlier bugs back in scratch copies, and removed the row lock in a fourth: the tests failed on all four. |
| 25 | 2026-12-26 | Claude Code | Test rider locations: send a ping, find nearby riders, check they go offline after 60 seconds. | I wrote the code. AI changed no app code. `OFFLINE_AFTER` was text instead of a number; I fixed it during the test. The app did not start because of `ge=85` (should be `-85`) in my `app/eval/router.py`; AI also found a missing `BaseModel` and `details=` instead of `detail=` there. Left for me, logged in `docs/error.log`. | AI sent the ping through a scratch copy with the three eval lines corrected. My own `find_nearby_riders` then gave `[3]`, and `[]` after a minute. In the copy, `/api/eval/actors` worked and `pytest` gave 167 pass; my current code cannot start. |
| 26 | 2026-12-26 | Claude Code | Retest rider locations and `/api/eval/actors` after I fixed the three lines from row 25. | I made the fixes. No new bugs found. AI changed no app code and marked the three entries in `docs/error.log` fixed. | AI ran it on my real code: ping accepted, `find_nearby_riders` gave `[3]`, then `[]` after 62 seconds; bad pings refused; `/api/eval/actors` returned the brief's format and gave 404 when turned off. `pytest`: 167 pass. |
| 27 | 2026-12-26 | Claude Code | Add tests for riders and `/api/eval/actors`, and update `ARCHITECTURE.md`. | AI wrote `tests/test_riders.py` and `tests/test_eval.py` (17 tests), moved the shared test setup into `tests/conftest.py`, and wrote the rider, offers and eval parts of `ARCHITECTURE.md`. No app code changed. TODO(me): read them. | AI ran `pytest`: 184 pass. It put 12 deliberate bugs into scratch copies, one at a time: the tests failed on all 12. |
| 28 | 2026-12-26 | Claude Code | Review and test my dispatch code and worker. | I wrote the code. AI found `.with_for_update()` outside the query in `expire_offer` (I fixed it) and suggested rotating riders by number of offers. My first version of that line had a leftover `r in`, which crashes every dispatch. AI also found that a failing job can get one try too many when several workers run. I fixed the first; the second is still open in `docs/error.log`. No app code changed by AI. | AI ran the real app and worker on a temporary database: dispatch failed. After my fix, on my real code: offer in 1.3 s, new offer at 30 s, riders rotate, and with 6 workers, 60 orders and 20 riders no rider went over capacity and no order had two live offers. `pytest`: 184 pass (none cover dispatch yet). |
| 29 | 2026-12-26 | Claude Code | Test the whole trip: offer, accept, late accept, pick up, deliver. | I wrote the accept code. The path said `{offerId}` but the argument was `offer_id`; I fixed that during the test. AI found that my route has the same name as the imported `accept_offer`, so it calls itself and returns 500; left for me, logged in `docs/error.log`. No app code changed by AI. | AI ran the real app and worker on a temporary database: accept gave 500. With the route renamed in a scratch copy, the whole trip passed. Race test on `accept_offer` (4 workers, 20 riders, 60 orders, 3 accepts at once): no double assignment, nobody over capacity, no deadlocks. |
| 30 | 2026-12-26 | Claude Code | Retest the whole trip after I fixed the accept name clash. | My fix for accept was right, but I imported the dispatch module as `service`, the same name as the riders one, so sending a location and listing offers returned 500. Left for me, logged in `docs/error.log`. No app code changed by AI. | AI ran `pytest`: 2 failed (rider tests), 182 passed. With the import renamed in a scratch copy, the whole trip and all 184 tests passed. |
| 31 | 2026-12-26 | Claude Code | Retest the whole trip after I fixed the import clash. | I made the fix. No new bugs found. AI changed no app code and marked the entry in `docs/error.log` fixed. | AI ran the real app and worker on my real code with a temporary database: offer, accept, accept again, late accept (409), pick up and deliver all passed. Race test (4 workers, 20 riders, 60 orders, 3 accepts at once): no double assignment, nobody over capacity, all delivered. `pytest`: 184 pass. |
| 32 | 2026-12-26 | Claude Code | Add dispatch tests and update `ARCHITECTURE.md`. | AI wrote `tests/test_dispatch.py` (18 tests, including races), moved the `new_user` setup into `tests/conftest.py`, and wrote the dispatch, accept and locking parts of `ARCHITECTURE.md`. No app code changed. TODO(me): read them. | AI ran `pytest` three times: 202 pass each time. It put 15 deliberate bugs into scratch copies, one at a time: the first version missed two (the order locks), so it added a test for each, and then all 15 were caught. |

Other AI tools used: TODO(me) add any (and who raised the paise question, row 8).
