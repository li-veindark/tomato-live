"""POST /api/orders/{id}/status, tested against a real Postgres.

Needs Postgres running (docker compose up -d postgres). Without it, these tests
are skipped. They use a temporary database (see conftest.py), so your own data is
never touched.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.auth.security import create_token
from app.models import Job, Offer, Order, OrderEvent, OrderStatus, Restaurant, Rider, Role, User

# Written out again here on purpose. Importing TRANSITIONS from the app would
# only compare the code with itself.
ALLOWED = {
    ("PLACED", "ACCEPTED"): {"RESTAURANT"},
    ("ACCEPTED", "READY"): {"RESTAURANT"},
    ("READY", "PICKED_UP"): {"RIDER"},
    ("PICKED_UP", "DELIVERED"): {"RIDER"},
    ("PLACED", "CANCELLED"): {"CUSTOMER", "RESTAURANT", "ADMIN"},
    ("ACCEPTED", "CANCELLED"): {"RESTAURANT", "ADMIN"},
    ("READY", "CANCELLED"): {"ADMIN"},
}
STATUSES = [s.value for s in OrderStatus]
ROLES = [r.value for r in Role]


# ---------------------------------------------------------------- setup


@pytest.fixture(scope="module")
def users(Session):
    """One user per role who is part of the order, plus three who are not."""
    ids = {}
    with Session() as db:
        for name in ROLES + ["OTHER_CUSTOMER", "OTHER_RESTAURANT", "OTHER_RIDER"]:
            role = name.removeprefix("OTHER_")
            user = User(name=name, user_role=Role[role])
            db.add(user)
            db.flush()  # gives us user.id
            if role == "RIDER":
                db.add(Rider(user_id=user.id))
            if role == "RESTAURANT":
                db.add(Restaurant(user_id=user.id, lat=28.46, lng=77.03))
            ids[name] = user.id
        db.commit()
    return ids


@pytest.fixture
def new_order(Session, users):
    def make(status="PLACED", paid=True):
        with Session() as db:
            order = Order(
                customer_id=users["CUSTOMER"],
                restaurant_id=users["RESTAURANT"],
                rider_id=users["RIDER"],
                delivery_lat=28.46,
                delivery_lng=77.03,
                status=OrderStatus[status],
                total=250,
                idempotency_key=str(uuid.uuid4()),
                paid_at=datetime.now(timezone.utc) if paid else None,
            )
            db.add(order)
            db.commit()
            return order.id

    return make


@pytest.fixture
def change(client, users):
    """Call the endpoint as the given user."""

    def call(order_id, status, who):
        token = create_token(users[who], who.removeprefix("OTHER_"))
        return client.post(
            f"/api/orders/{order_id}/status",
            json={"status": status},
            headers={"Authorization": f"Bearer {token}"},
        )

    return call


@pytest.fixture
def saved(Session):
    """Read back what is really in the database."""

    class Saved:
        def status(self, order_id):
            with Session() as db:
                return db.get(Order, order_id).status.value

        def rows(self, model, order_id):
            with Session() as db:
                query = select(model).where(model.order_id == order_id).order_by(model.id)
                return list(db.scalars(query))

    return Saved()


# ---------------------------------------------------------------- transitions


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("new", STATUSES)
@pytest.mark.parametrize("old", STATUSES)
def test_every_transition_and_role(new_order, change, saved, old, new, role):
    order_id = new_order(old)
    response = change(order_id, new, role)
    history = saved.rows(OrderEvent, order_id)

    if role in ALLOWED.get((old, new), set()):
        assert response.status_code == 200
        assert response.json()["id"] == order_id
        assert response.json()["status"] == new
        assert saved.status(order_id) == new
        details = [e.details for e in history if e.event == new]
        assert details == [{"from": old, "to": new, "by": role}]
    else:
        # 403: a real move, but not for this role. 409: no such move
        assert response.status_code == (403 if (old, new) in ALLOWED else 409)
        assert saved.status(order_id) == old
        assert history == []


# ---------------------------------------------------------------- who and what is refused


@pytest.mark.parametrize("who", ["OTHER_CUSTOMER", "OTHER_RESTAURANT", "OTHER_RIDER"])
def test_someone_elses_order_is_403(new_order, change, saved, who):
    order_id = new_order()
    assert change(order_id, "CANCELLED", who).status_code == 403
    assert saved.status(order_id) == "PLACED"


def test_no_token_is_401(client, new_order):
    response = client.post(f"/api/orders/{new_order()}/status", json={"status": "ACCEPTED"})
    assert response.status_code == 401


def test_unpaid_order_cannot_be_accepted(new_order, change, saved):
    order_id = new_order(paid=False)
    assert change(order_id, "ACCEPTED", "RESTAURANT").status_code == 409
    assert saved.status(order_id) == "PLACED"


def test_unknown_order_is_404(change):
    assert change(999_999, "ACCEPTED", "ADMIN").status_code == 404


@pytest.mark.parametrize("order_id", [0, 2**31, "abc"])
def test_bad_order_id_is_422(change, order_id):
    assert change(order_id, "ACCEPTED", "ADMIN").status_code == 422


@pytest.mark.parametrize("status", ["BANANA", "", None])
def test_bad_status_is_422(new_order, change, status):
    assert change(new_order(), status, "ADMIN").status_code == 422


# ---------------------------------------------------------------- side effects


def test_ready_leaves_one_dispatch_job(new_order, change, saved):
    order_id = new_order("ACCEPTED")
    change(order_id, "READY", "RESTAURANT")
    jobs = saved.rows(Job, order_id)
    assert [(j.type.value, j.status.value) for j in jobs] == [("DISPATCH", "PENDING")]


def test_cancel_expires_the_pending_offer(Session, users, new_order, change, saved):
    order_id = new_order("READY")
    with Session() as db:
        expires = datetime.now(timezone.utc) + timedelta(seconds=30)
        db.add(Offer(order_id=order_id, rider_id=users["OTHER_RIDER"], expires_at=expires))
        db.commit()

    assert change(order_id, "CANCELLED", "ADMIN").status_code == 200
    assert [o.status.value for o in saved.rows(Offer, order_id)] == ["EXPIRED"]


@pytest.mark.parametrize(
    "paid, events", [(True, ["CANCELLED", "REFUND_NEEDED"]), (False, ["CANCELLED"])]
)
def test_cancel_notes_a_refund_only_if_paid(new_order, change, saved, paid, events):
    order_id = new_order(paid=paid)
    change(order_id, "CANCELLED", "CUSTOMER")
    history = saved.rows(OrderEvent, order_id)
    assert sorted(e.event for e in history) == events
    refunds = [e.details for e in history if e.event == "REFUND_NEEDED"]
    assert refunds == ([{"amount": "250.00"}] if paid else [])


# ---------------------------------------------------------------- requests at the same time


def test_parallel_ready_calls_make_one_job(new_order, change, saved):
    order_id = new_order("ACCEPTED")
    with ThreadPoolExecutor(10) as pool:
        calls = [pool.submit(change, order_id, "READY", "RESTAURANT") for _ in range(10)]
    codes = sorted(call.result().status_code for call in calls)

    assert codes == [200] + [409] * 9
    assert len(saved.rows(Job, order_id)) == 1


def test_accept_and_cancel_together_only_one_wins(new_order, change, saved):
    for _ in range(10):
        order_id = new_order()
        with ThreadPoolExecutor(2) as pool:
            accept = pool.submit(change, order_id, "ACCEPTED", "RESTAURANT")
            cancel = pool.submit(change, order_id, "CANCELLED", "CUSTOMER")
        codes = (accept.result().status_code, cancel.result().status_code)

        # The loser is refused: a customer cannot cancel an ACCEPTED order (403),
        # and nobody can accept a CANCELLED one (409)
        assert (codes, saved.status(order_id)) in [
            ((200, 403), "ACCEPTED"),
            ((409, 200), "CANCELLED"),
        ]
