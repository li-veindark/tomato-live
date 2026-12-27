"""Dispatch worker: a plain Python loop in its own process. No Celery.

Run it with:  python -m worker.main

Each pass tries to claim one due job from the jobs table. If there was
nothing to do, it sleeps briefly. Several copies can run side by side;
FOR UPDATE SKIP LOCKED keeps them from grabbing the same job.
"""

import logging
import time
from datetime import timedelta
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy import func, select
from app.config import get_settings
from app.db import SessionLocal
from app.models import Job, JobStatus, JobType
from app.dispatch.service import dispatch_order, expire_offer

log = logging.getLogger("worker")

RETRY_SECONDS = 2
MAX_ATTEMPTS = 5


def run_once(db: Session) -> bool:
    """Process at most one job. Return True if a job was processed."""
    # 1. Get one job: PENDING, run_at <= func.now(), oldest run_at first
    job = db.scalar(select(Job).where(
        Job.status == JobStatus.PENDING,
        Job.run_at <= func.now(),
    ).order_by(Job.run_at).limit(1).with_for_update(skip_locked=True))

    # 2. No job? return False
    if job is None:
        return False
    
    job_id = job.id

    try:
        # 3. DISPATCH: finished = dispatch_order(...)
        # OFFER_TIMEOUT: expire_offer(...), and finished = True
        # The savepoint (begin_nested) means an error undoes only this work.
        # The job stays locked, so no other worker can take it before
        # the failed attempt is saved below.
        with db.begin_nested():
            if job.type == JobType.DISPATCH:
                finished = dispatch_order(db, job.order_id)
            else:
                expire_offer(db, job.order_id)
                finished = True

        # 4. finished? status = DONE
        # not finished? run_at = 2 seconds from now
        if finished:
            job.status = JobStatus.DONE
        else:
            job.run_at = func.now() + timedelta(seconds=RETRY_SECONDS)

        db.commit()
    except Exception as error:
        log.exception("job %s failed", job_id)

        # Lost the database connection: Postgres has already undone everything,
        # and the job is still PENDING, so a later pass tries it again
        if isinstance(error, DBAPIError) and error.connection_invalidated:
            db.rollback()
            return False

        # 5. Add 1 to attempts, and save str(error) in last_error
        job.attempts += 1
        job.last_error = str(error)

        # 6. attempts >= MAX_ATTEMPTS? status = FAILED
        #    otherwise run_at = 2 seconds from now
        if job.attempts >= MAX_ATTEMPTS:
            job.status = JobStatus.FAILED
        else:
            job.run_at = func.now() + timedelta(seconds=RETRY_SECONDS)
        
        db.commit()
    return True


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
