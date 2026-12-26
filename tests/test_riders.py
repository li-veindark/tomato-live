"""Rider locations, nearby search and the offers list, on real Redis and Postgres.

Skipped if Redis or Postgres is not running (docker compose up -d postgres redis).
"""

import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.auth.security import create_token
from app.models import Offer, OfferStatus, Order, Restaurant, Rider, Role, User
from app.riders import service

HERE = (28.4595, 77.0266)

pytestmark = pytest.mark.usefixtures("own_redis_keys")  # for every test in this file


# ---------------------------------------------------------------- setup


@pytest.fixture
def new_user(Session):
    """Create a user, and return their id and login header."""

    def make(role="RIDER"):
        with Session() as db:
            user = User(name=role, user_role=Role[role])
            db.add(user)
            db.flush()  # gives us user.id
            if role == "RIDER":
                db.add(Rider(user_id=user.id))
            if role == "RESTAURANT":
                db.add(Restaurant(user_id=user.id, lat=HERE[0], lng=HERE[1]))
            db.commit()
            return user.id, {"Authorization": f"Bearer {create_token(user.id, role)}"}

    return make


def silent_for(rider_id, seconds):
    """Pretend the rider's last ping was this long ago."""
    service.redis_client.zadd(service.LAST_SEEN, {str(rider_id): time.time() - seconds})


# ---------------------------------------------------------------- POST /location


def test_ping_makes_the_rider_findable(client, new_user):
    rider_id, login = new_user()
    body = {"lat": 28.46, "lng": 77.03}
    response = client.post(f"/api/riders/{rider_id}/location", json=body, headers=login)
    assert response.status_code == 200
    assert service.find_nearby_riders(*HERE, 3) == [rider_id]


def test_ping_needs_a_token(client, new_user):
    rider_id, _ = new_user()
    response = client.post(f"/api/riders/{rider_id}/location", json={"lat": 28.46, "lng": 77.03})
    assert response.status_code == 401


def test_only_the_rider_can_send_their_location(client, new_user):
    rider_id, _ = new_user()
    for role in ("RIDER", "CUSTOMER"):  # another rider, and someone who isn't a rider
        _, login = new_user(role)
        body = {"lat": 28.46, "lng": 77.03}
        response = client.post(f"/api/riders/{rider_id}/location", json=body, headers=login)
        assert response.status_code == 403
    assert service.find_nearby_riders(*HERE, 3) == []


@pytest.mark.parametrize(
    "body", [{"lat": 86, "lng": 77}, {"lat": -86, "lng": 77}, {"lat": 28, "lng": 181}, {"lat": 28}, {}]
)
def test_bad_location_is_422(client, new_user, body):
    rider_id, login = new_user()
    response = client.post(f"/api/riders/{rider_id}/location", json=body, headers=login)
    assert response.status_code == 422


# ---------------------------------------------------------------- find_nearby_riders


def test_nearest_first_and_far_riders_left_out():
    service.save_location(1, 28.4700, 77.0266)  # about 1.2 km away
    service.save_location(2, 28.4600, 77.0266)  # about 0.1 km away
    service.save_location(3, 28.6000, 77.2000)  # over 20 km away
    assert service.find_nearby_riders(*HERE, 3) == [2, 1]


def test_new_ping_replaces_the_old_place():
    service.save_location(1, *HERE)
    service.save_location(1, 28.6000, 77.2000)
    assert service.find_nearby_riders(*HERE, 3) == []


def test_rider_goes_offline_after_60_seconds_and_comes_back():
    service.save_location(1, *HERE)
    silent_for(1, 55)
    assert service.find_nearby_riders(*HERE, 3) == [1]
    silent_for(1, 61)
    assert service.find_nearby_riders(*HERE, 3) == []
    service.save_location(1, *HERE)
    assert service.find_nearby_riders(*HERE, 3) == [1]


# ---------------------------------------------------------------- GET /offers


def test_offers_lists_only_my_open_offers(client, Session, new_user):
    rider_id, login = new_user()
    other_rider_id, _ = new_user()
    customer_id, _ = new_user("CUSTOMER")
    restaurant_id, _ = new_user("RESTAURANT")
    later = datetime.now(timezone.utc) + timedelta(seconds=30)
    earlier = datetime.now(timezone.utc) - timedelta(seconds=1)

    def add_offer(db, rider, status, expires_at):
        order = Order(
            customer_id=customer_id,
            restaurant_id=restaurant_id,
            delivery_lat=HERE[0],
            delivery_lng=HERE[1],
            total=250,
            idempotency_key=str(uuid.uuid4()),
        )
        db.add(order)
        db.flush()  # gives us order.id
        offer = Offer(order_id=order.id, rider_id=rider, status=status, expires_at=expires_at)
        db.add(offer)
        db.flush()
        return {"offer_id": offer.id, "order_id": order.id}

    with Session() as db:
        mine = add_offer(db, rider_id, OfferStatus.PENDING, later)
        add_offer(db, rider_id, OfferStatus.PENDING, earlier)  # too late
        add_offer(db, rider_id, OfferStatus.ACCEPTED, later)  # already taken
        add_offer(db, rider_id, OfferStatus.EXPIRED, later)
        add_offer(db, other_rider_id, OfferStatus.PENDING, later)  # not mine
        db.commit()

    response = client.get(f"/api/riders/{rider_id}/offers", headers=login)
    assert response.status_code == 200
    assert response.json() == {"offers": [mine]}


def test_cannot_see_another_riders_offers(client, new_user):
    rider_id, _ = new_user()
    _, login = new_user()
    assert client.get(f"/api/riders/{rider_id}/offers", headers=login).status_code == 403
