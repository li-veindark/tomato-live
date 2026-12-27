"""Dispatch, offers and accepting (M4), including races, on real Postgres and Redis.

Skipped if they are not running (docker compose up -d postgres redis).
Nothing here waits 30 seconds: make_offer_late() moves the times into the past instead.
"""

import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select, update

import worker.main as worker
from app.models import Job, Offer, OfferStatus, Order, OrderEvent, OrderStatus
from app.riders import service as riders

PLACE = (28.4595, 77.0266)  # where new_user() puts every restaurant

pytestmark = pytest.mark.usefixtures("own_redis_keys")


# ---------------------------------------------------------------- setup


@pytest.fixture(autouse=True)
def empty_queue(Session):
    """Other tests leave jobs behind in the temporary database. Start without them."""
    with Session() as db:
        db.execute(delete(Job))
        db.commit()


@pytest.fixture
def new_rider(new_user):
    """An online rider, this far north of the restaurant."""

    def make(km=0.1, capacity=2):
        rider_id, login = new_user("RIDER", capacity)
        riders.save_location(rider_id, PLACE[0] + km / 111, PLACE[1])  # 1 degree is 111 km
        return rider_id, login

    return make


@pytest.fixture
def people(new_user):
    return {role: new_user(role) for role in ("CUSTOMER", "RESTAURANT", "ADMIN")}


@pytest.fixture
def ready_order(Session, people):
    """A READY order. It gets its DISPATCH job(s) too, unless jobs=0."""

    def make(jobs=1, rider_id=None):
        with Session() as db:
            order = Order(
                customer_id=people["CUSTOMER"][0],
                restaurant_id=people["RESTAURANT"][0],
                rider_id=rider_id,
                delivery_lat=PLACE[0],
                delivery_lng=PLACE[1],
                status=OrderStatus.READY,
                total=250,
                idempotency_key=str(uuid.uuid4()),
                paid_at=datetime.now(timezone.utc),
            )
            db.add(order)
            db.flush()  # gives us order.id
            for _ in range(jobs):
                db.add(Job(order_id=order.id, type="DISPATCH"))
            db.commit()
            return order.id

    return make


@pytest.fixture
def add_offer(Session):
    """Put an offer in the database directly, without the worker."""

    def add(order_id, rider_id):
        with Session() as db:
            expires = datetime.now(timezone.utc) + timedelta(seconds=30)
            offer = Offer(order_id=order_id, rider_id=rider_id, expires_at=expires)
            db.add(offer)
            db.commit()
            return offer.id

    return add


@pytest.fixture
def run_worker(Session):
    """Do every job that is due now."""

    def run(_=None):
        with Session() as db:
            while worker.run_once(db):
                pass

    return run


@pytest.fixture
def rows(Session):
    def get(model, order_id):
        with Session() as db:
            query = select(model).where(model.order_id == order_id).order_by(model.id)
            return list(db.scalars(query))

    return get


@pytest.fixture
def make_offer_late(Session):
    """Pretend 30 seconds have passed for this order's offer and its jobs."""

    def make(order_id):
        past = func.now() - timedelta(seconds=1)
        with Session() as db:
            db.execute(
                update(Offer)
                .where(Offer.order_id == order_id, Offer.status == OfferStatus.PENDING)
                .values(expires_at=past)
            )
            db.execute(update(Job).where(Job.order_id == order_id).values(run_at=past))
            db.commit()

    return make


@pytest.fixture
def accept(client):
    def call(rider, offer_id):
        rider_id, login = rider
        return client.post(f"/api/riders/{rider_id}/offers/{offer_id}/accept", headers=login)

    return call


def offered_to(offers):
    return [(o.rider_id, o.status.value) for o in offers]


# ---------------------------------------------------------------- who gets the offer


def test_nearest_rider_gets_the_offer(new_rider, ready_order, run_worker, rows):
    new_rider(km=2)
    near, _ = new_rider(km=0.5)
    order_id = ready_order()
    run_worker()
    assert offered_to(rows(Offer, order_id)) == [(near, "PENDING")]


def test_order_waits_until_a_rider_is_in_range(
    new_rider, ready_order, run_worker, make_offer_late, rows
):
    new_rider(km=4)  # the radius is 3 km
    order_id = ready_order()
    run_worker()
    assert rows(Offer, order_id) == []
    assert [j.status.value for j in rows(Job, order_id)] == ["PENDING"]  # tries again later

    near, _ = new_rider(km=1)
    make_offer_late(order_id)  # the retry is due
    run_worker()
    assert offered_to(rows(Offer, order_id)) == [(near, "PENDING")]


def test_full_rider_is_skipped(new_rider, ready_order, run_worker, rows):
    """An order being delivered and an open offer both take up a place."""
    near, _ = new_rider(km=0.1, capacity=2)
    far, _ = new_rider(km=1)
    ready_order(jobs=0, rider_id=near)
    got = []
    for _ in range(2):
        order_id = ready_order()
        run_worker()
        got += [o.rider_id for o in rows(Offer, order_id)]
    assert got == [near, far]


def test_two_jobs_for_one_order_make_one_offer(new_rider, ready_order, run_worker, rows):
    new_rider()
    new_rider()
    order_id = ready_order(jobs=2)
    run_worker()
    assert len(rows(Offer, order_id)) == 1


# ---------------------------------------------------------------- 30-second timeout


def test_late_offers_go_round_all_riders(new_rider, ready_order, run_worker, make_offer_late, rows):
    a, b, c = [new_rider(km=km)[0] for km in (0.1, 0.5, 1)]
    order_id = ready_order()
    run_worker()
    for _ in range(4):
        make_offer_late(order_id)
        run_worker()

    offers = rows(Offer, order_id)
    assert [o.rider_id for o in offers] == [a, b, c, a, b]
    assert [o.status.value for o in offers] == ["EXPIRED"] * 4 + ["PENDING"]


def test_timeout_does_nothing_before_its_time_or_after_accept(
    new_rider, ready_order, run_worker, make_offer_late, accept, rows
):
    rider = new_rider()
    order_id = ready_order()
    run_worker()
    run_worker()
    [offer] = rows(Offer, order_id)
    assert offer.status == OfferStatus.PENDING

    assert accept(rider, offer.id).status_code == 200
    make_offer_late(order_id)
    run_worker()
    assert offered_to(rows(Offer, order_id)) == [(rider[0], "ACCEPTED")]


# ---------------------------------------------------------------- accept


def test_whole_trip(client, new_rider, ready_order, run_worker, accept, rows):
    rider = new_rider()
    order_id = ready_order()
    run_worker()
    [offer] = client.get(f"/api/riders/{rider[0]}/offers", headers=rider[1]).json()["offers"]
    assert offer["order_id"] == order_id

    first = accept(rider, offer["offer_id"])
    assert first.status_code == 200
    assert (first.json()["id"], first.json()["rider_id"]) == (order_id, rider[0])
    again = accept(rider, offer["offer_id"])  # the app retried
    assert (again.status_code, again.json()) == (200, first.json())

    for status in ("PICKED_UP", "DELIVERED"):
        url = f"/api/orders/{order_id}/status"
        assert client.post(url, json={"status": status}, headers=rider[1]).status_code == 200
    events = [e.event for e in rows(OrderEvent, order_id)]
    assert events == ["OFFER_SENT", "OFFER_ACCEPTED", "PICKED_UP", "DELIVERED"]


def test_late_accept_is_409_even_before_the_worker_expires_it(
    new_rider, ready_order, run_worker, make_offer_late, accept, rows
):
    rider = new_rider()
    order_id = ready_order()
    run_worker()
    make_offer_late(order_id)
    [offer] = rows(Offer, order_id)
    assert offer.status == OfferStatus.PENDING  # the worker has not run yet
    assert accept(rider, offer.id).status_code == 409


def test_cannot_accept_a_cancelled_order(client, people, new_rider, ready_order, add_offer, accept):
    rider = new_rider()
    order_id = ready_order(jobs=0)
    offer_id = add_offer(order_id, rider[0])
    url = f"/api/orders/{order_id}/status"
    client.post(url, json={"status": "CANCELLED"}, headers=people["ADMIN"][1])
    assert accept(rider, offer_id).status_code == 409


def test_full_rider_cannot_accept(new_rider, ready_order, add_offer, accept):
    rider = new_rider(capacity=1)
    ready_order(jobs=0, rider_id=rider[0])
    offer_id = add_offer(ready_order(jobs=0), rider[0])
    assert accept(rider, offer_id).status_code == 409


def test_who_can_accept(client, people, new_rider, ready_order, add_offer, accept):
    rider, other = new_rider(), new_rider()
    offer_id = add_offer(ready_order(jobs=0), rider[0])
    assert accept((rider[0], {}), offer_id).status_code == 401
    assert accept((rider[0], people["CUSTOMER"][1]), offer_id).status_code == 403
    assert accept((rider[0], other[1]), offer_id).status_code == 403  # not their account
    assert accept(other, offer_id).status_code == 404  # not their offer
    assert accept(rider, 999_999).status_code == 404
    assert accept(rider, offer_id).status_code == 200


# ---------------------------------------------------------------- worker errors


def test_failing_job_is_given_up_after_5_tries(monkeypatch, ready_order, run_worker, make_offer_late, rows):
    def broken(db, order_id):
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "dispatch_order", broken)
    order_id = ready_order()
    for _ in range(7):
        run_worker()
        make_offer_late(order_id)  # the retry is due
    [job] = rows(Job, order_id)
    assert (job.status.value, job.attempts, job.last_error) == ("FAILED", 5, "boom")


def test_failing_job_stays_locked_until_the_attempt_is_saved(
    monkeypatch, Session, ready_order, run_worker, rows
):
    """Otherwise another worker takes it in between, and it runs more than 5 times."""
    order_id, free = ready_order(), []

    def fail(db, order_id):
        db.add(OrderEvent(order_id=order_id, event="HALF_DONE"))
        db.flush()
        raise RuntimeError("boom")

    def look_from_another_worker(*args):
        with Session() as db:
            free.append(db.scalar(select(Job.id).with_for_update(skip_locked=True)))

    monkeypatch.setattr(worker, "dispatch_order", fail)
    monkeypatch.setattr(worker.log, "exception", look_from_another_worker)
    run_worker()

    assert free == [None]  # it failed once, and nobody else could take the job
    assert rows(Job, order_id)[0].attempts == 1
    assert rows(OrderEvent, order_id) == []  # the half-done work was undone


# ---------------------------------------------------------------- races


def test_parallel_workers_never_overfill_a_rider(new_rider, ready_order, run_worker, rows):
    rider_ids = [new_rider(km=0.1 * n)[0] for n in range(1, 5)]
    order_ids = [ready_order(jobs=2) for _ in range(20)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(run_worker, range(8)))

    offers = [rows(Offer, order_id) for order_id in order_ids]
    assert max(len(o) for o in offers) == 1  # never two offers for one order
    load = Counter(o.rider_id for one in offers for o in one)
    assert set(load) <= set(rider_ids)
    assert max(load.values()) <= 2  # never over capacity


def test_parallel_accepts_give_one_rider_one_order(new_rider, ready_order, add_offer, accept, rows):
    rider = new_rider()
    order_id = ready_order(jobs=0)
    offer_id = add_offer(order_id, rider[0])
    with ThreadPoolExecutor(10) as pool:
        answers = list(pool.map(lambda _: accept(rider, offer_id), range(10)))
    assert {a.status_code for a in answers} == {200}  # retries get the same order back
    assert len(rows(OrderEvent, order_id)) == 1  # but it was accepted once


def test_parallel_accepts_never_go_over_capacity(new_rider, ready_order, add_offer, accept):
    for _ in range(5):
        rider = new_rider(capacity=1)
        offers = [add_offer(ready_order(jobs=0), rider[0]) for _ in range(4)]
        with ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda offer_id: accept(rider, offer_id), offers))
        assert sorted(a.status_code for a in answers) == [200, 409, 409, 409]


def test_accept_and_cancel_together(client, people, new_rider, ready_order, add_offer, accept, rows):
    admin = people["ADMIN"][1]
    for _ in range(10):
        rider = new_rider()
        order_id = ready_order(jobs=0)
        offer_id = add_offer(order_id, rider[0])
        url = f"/api/orders/{order_id}/status"
        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(accept, rider, offer_id)
            c = pool.submit(client.post, url, json={"status": "CANCELLED"}, headers=admin)
        assert c.result().status_code == 200
        # Accepted first, then cancelled. Or cancelled first, so the accept is refused
        [offer] = rows(Offer, order_id)
        assert (a.result().status_code, offer.status.value) in [(200, "ACCEPTED"), (409, "EXPIRED")]


def while_cancelling(Session, order_id, action):
    """Run action while another request is halfway through cancelling the order.

    The cancel holds the order's lock, so action has to wait and then see CANCELLED.
    Without a lock in action, it would carry on with the old READY status.
    """
    with Session() as db, ThreadPoolExecutor(1) as pool:
        cancel = update(Order).where(Order.id == order_id).values(status=OrderStatus.CANCELLED)
        db.execute(cancel)
        running = pool.submit(action)
        time.sleep(0.3)  # give action time to reach the lock
        db.commit()
        return running.result()


def test_accept_waits_for_a_cancel_in_progress(Session, new_rider, ready_order, add_offer, accept):
    rider = new_rider()
    order_id = ready_order(jobs=0)
    offer_id = add_offer(order_id, rider[0])
    answer = while_cancelling(Session, order_id, lambda: accept(rider, offer_id))
    assert answer.status_code == 409


def test_dispatch_waits_for_a_cancel_in_progress(Session, new_rider, ready_order, run_worker, rows):
    new_rider()
    order_id = ready_order()
    while_cancelling(Session, order_id, run_worker)
    assert rows(Offer, order_id) == []
