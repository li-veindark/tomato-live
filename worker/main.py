"""Dispatch worker: a plain Python loop in its own process. No Celery.

Run it with:  python -m worker.main

Each pass tries to claim one due job from the jobs table. If there was
nothing to do, it sleeps briefly. Several copies can run side by side;
FOR UPDATE SKIP LOCKED keeps them from grabbing the same job.
"""

import logging
import time

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal

log = logging.getLogger("worker")


def run_once(db: Session) -> bool:
    """Process at most one job. Return True if a job was processed."""
    # TODO(you): claim one job: status = PENDING and run_at <= now(),
    #            SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1, inside a transaction.
    # TODO(you): route by type: DISPATCH / OFFER_TIMEOUT -> app.dispatch.service.
    # TODO(you): mark it DONE in the same transaction. On error: bump attempts,
    #            save last_error, and retry later (run_at) or mark it FAILED.
    return False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    poll_seconds = get_settings().worker_poll_seconds
    log.info("worker started, polling every %ss", poll_seconds)
    while True:
        with SessionLocal() as db:
            did_work = run_once(db)
        if not did_work:
            time.sleep(poll_seconds)


if __name__ == "__main__":
    main()
