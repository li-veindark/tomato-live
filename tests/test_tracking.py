"""Live tracking (M5): access, the event stream and the ETA, on real Postgres and Redis.

Skipped if they are not running (docker compose up -d postgres redis).
TestClient only hands over a stream once it has ended, so watch() reads it in a thread.
"""

import asyncio
import json
import random
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import redis

from app.models import Offer, Order, OrderStatus, Restaurant
from app.riders import service as riders
from app.tracking import service as tracking

RESTAURANT = (28.4595, 77.0266)  # where new_user() puts every restaurant
CUSTOMER = (28.48, 77.05)
SAME_KEY = tracking.LOCATIONS == riders.LOCATIONS  # read before the tests rename the keys


@pytest.fixture(autouse=True)
def use_test_data(Session, own_redis_keys, monkeypatch):
    monkeypatch.setattr(tracking, "SessionLocal", Session)
    monkeypatch.setattr(tracking, "LOCATIONS", riders.LOCATIONS)


@pytest.fixture
def people(new_user):
    return {role: new_user(role) for role in ("CUSTOMER", "RESTAURANT", "RIDER", "ADMIN")}


@pytest.fixture
def new_order(Session, people):
    """A paid order. Big random ids, so its channel is never one that a running app uses."""

    def make(status, with_rider=False):
        order_id = random.randint(1_000_000_000, 2_000_000_000)
        with Session() as db:
            db.add(
                Order(
                    id=order_id,
                    customer_id=people["CUSTOMER"][0],
                    restaurant_id=people["RESTAURANT"][0],
                    rider_id=people["RIDER"][0] if with_rider else None,
                    delivery_lat=CUSTOMER[0],
                    delivery_lng=CUSTOMER[1],
                    status=OrderStatus[status],
                    total=250,
                    idempotency_key=str(uuid.uuid4()),
                    paid_at=datetime.now(timezone.utc),
                )
            )
            db.commit()
        return order_id

    return make


@pytest.fixture
def act(client, people):
    """Send a request as one of the people, and check it worked."""

    def send(role, path, body=None):
        response = client.post(path, json=body, headers=people[role][1])
        assert response.status_code == 200, response.text

    return send


def read_events(text):
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def watch(client, people, monkeypatch):
    """Open the stream as the customer. Returns a function that waits for the end."""
    load_update = tracking.load_update

    def start(order_id):
        first_sent, result = threading.Event(), []

        def load(order_id):
            update = load_update(order_id)
            first_sent.set()
            return update

        monkeypatch.setattr(tracking, "load_update", load)
        url, login = f"/api/orders/{order_id}/track", people["CUSTOMER"][1]
        thread = threading.Thread(
            target=lambda: result.append(client.get(url, headers=login)), daemon=True
        )
        thread.start()
        assert first_sent.wait(5), "the stream did not start"

        def finish():
            thread.join(5)
            assert result, "the stream did not close"
            return read_events(result[0].text)

        return finish

    return start


@pytest.fixture
def messages():
    """Collect what is published for one order."""
    listeners = []

    def listen(order_id):
        pubsub = tracking.redis_client.pubsub(ignore_subscribe_messages=True)
        listeners.append(pubsub)
        pubsub.subscribe(f"order:{order_id}")
        pubsub.get_message(timeout=1)  # wait until we are really subscribed

        def read():
            found = []
            while (message := pubsub.get_message(timeout=0.3)) is not None:
                found.append(json.loads(message["data"]))
            return found

        return read

    yield listen
    for pubsub in listeners:
        pubsub.close()


def watchers(order_id):
    return tracking.redis_client.pubsub_numsub(f"order:{order_id}")[0][1]


# ---------------------------------------------------------------- who can watch


def test_needs_a_login(client, new_order):
    assert client.get(f"/api/orders/{new_order('DELIVERED')}/track").status_code == 401


def test_another_customer_cannot_watch(client, new_order, new_user):
    _, stranger = new_user("CUSTOMER")
    url = f"/api/orders/{new_order('DELIVERED')}/track"
    assert client.get(url, headers=stranger).status_code == 403


@pytest.mark.parametrize("order_id, code", [("999", 404), ("abc", 422), ("0", 422)])
def test_bad_order_id(client, people, order_id, code):
    url = f"/api/orders/{order_id}/track"
    assert client.get(url, headers=people["CUSTOMER"][1]).status_code == code


# ---------------------------------------------------------------- the stream


@pytest.mark.parametrize("status", ["DELIVERED", "CANCELLED"])
def test_finished_order_sends_one_event_and_closes(client, people, new_order, status):
    order_id = new_order(status)
    response = client.get(f"/api/orders/{order_id}/track", headers=people["CUSTOMER"][1])

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert read_events(response.text) == [
        {
            "order_id": order_id,
            "status": status,
            "rider_id": None,
            "rider_location": None,
            "eta_minutes": None,
        }
    ]


def test_whole_trip(Session, people, new_order, act, watch):
    order_id, rider_id = new_order("ACCEPTED"), people["RIDER"][0]
    status_url, location_url = f"/api/orders/{order_id}/status", f"/api/riders/{rider_id}/location"
    act("RIDER", location_url, {"lat": RESTAURANT[0], "lng": RESTAURANT[1]})
    finish = watch(order_id)

    act("RESTAURANT", status_url, {"status": "READY"})
    with Session() as db:
        offer = Offer(
            order_id=order_id,
            rider_id=rider_id,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=30),
        )
        db.add(offer)
        db.commit()
        offer_id = offer.id
    act("RIDER", f"/api/riders/{rider_id}/offers/{offer_id}/accept")
    act("RIDER", status_url, {"status": "PICKED_UP"})
    act("RIDER", location_url, {"lat": 28.47, "lng": 77.04})
    act("RIDER", location_url, {"lat": CUSTOMER[0], "lng": CUSTOMER[1]})
    act("RIDER", status_url, {"status": "DELIVERED"})

    events = finish()
    assert [e["status"] for e in events] == [
        "ACCEPTED", "READY", "READY", "PICKED_UP", "PICKED_UP", "PICKED_UP", "DELIVERED",
    ]  # fmt: skip
    assert [e["rider_id"] for e in events] == [None, None] + [rider_id] * 5
    assert events[4]["rider_location"] == pytest.approx({"lat": 28.47, "lng": 77.04}, abs=1e-4)

    etas = [e["eta_minutes"] for e in events]
    assert etas[:2] == [None, None] and etas[-1] is None  # no rider yet, and delivered
    assert etas[3] > etas[4] > etas[5] == 1  # drops as the rider gets closer


def test_change_while_the_first_event_is_loading_is_not_lost(new_order, act, monkeypatch):
    order_id = new_order("ACCEPTED")
    load_update = tracking.load_update

    def slow_load(order_id):
        update = load_update(order_id)
        act("ADMIN", f"/api/orders/{order_id}/status", {"status": "CANCELLED"})
        return update

    monkeypatch.setattr(tracking, "load_update", slow_load)

    async def read():
        return [chunk async for chunk in tracking.event_stream(order_id)]

    chunks = asyncio.run(asyncio.wait_for(read(), 5))
    assert [e["status"] for e in read_events("".join(chunks))] == ["ACCEPTED", "CANCELLED"]


def test_leaving_early_cleans_up(new_order):
    order_id = new_order("ACCEPTED")

    async def look_and_leave():
        stream = tracking.event_stream(order_id)
        await anext(stream)
        during = watchers(order_id)
        await stream.aclose()  # what happens when the customer closes the page
        return during

    assert asyncio.run(look_and_leave()) == 1
    deadline = time.time() + 3
    while watchers(order_id) and time.time() < deadline:
        time.sleep(0.05)
    assert watchers(order_id) == 0


def test_more_than_100_customers_can_watch(monkeypatch):
    """The Redis client stops at 100 connections unless told otherwise."""
    order_id = random.randint(1_000_000_000, 2_000_000_000)
    monkeypatch.setattr(tracking, "load_update", lambda order_id: {"status": "READY"})

    async def open_many():
        streams = [tracking.event_stream(order_id) for _ in range(150)]
        try:
            return await asyncio.gather(*(anext(s) for s in streams))
        finally:
            for stream in streams:
                await stream.aclose()

    assert len(asyncio.run(open_many())) == 150


# ---------------------------------------------------------------- what is published


def test_location_goes_only_to_orders_being_carried(people, new_order, act, messages):
    carried = [messages(new_order(s, with_rider=True)) for s in ("READY", "PICKED_UP")]
    others = [
        messages(new_order("DELIVERED", with_rider=True)),
        messages(new_order("CANCELLED", with_rider=True)),
        messages(new_order("READY")),  # no rider yet
    ]
    act("RIDER", f"/api/riders/{people['RIDER'][0]}/location", {"lat": 28.47, "lng": 77.04})

    for read in carried:
        (update,) = read()
        assert update["rider_location"] == pytest.approx({"lat": 28.47, "lng": 77.04}, abs=1e-4)
    assert [read() for read in others] == [[], [], []]


def test_status_change_works_when_redis_is_down(client, people, new_order, monkeypatch):
    def broken(*args):
        raise redis.ConnectionError("Redis is down")

    monkeypatch.setattr(tracking.redis_client, "publish", broken)
    monkeypatch.setattr(tracking.redis_client, "geopos", broken)
    order_id = new_order("READY", with_rider=True)
    response = client.post(
        f"/api/orders/{order_id}/status",
        json={"status": "PICKED_UP"},
        headers=people["RIDER"][1],
    )
    assert response.status_code == 200
    assert response.json()["status"] == "PICKED_UP"


def test_tracking_reads_the_same_redis_key_as_riders():
    assert SAME_KEY


# ---------------------------------------------------------------- ETA


def eta(status, place):
    order = Order(status=OrderStatus[status], delivery_lat=CUSTOMER[0], delivery_lng=CUSTOMER[1])
    return tracking.get_eta(order, Restaurant(lat=RESTAURANT[0], lng=RESTAURANT[1]), place)


def test_eta_before_pickup_goes_through_the_restaurant():
    # The rider is at the customer: 3.2 km to the restaurant and 3.2 km back, at 20 km/h
    assert eta("READY", CUSTOMER) == 20
    assert eta("PICKED_UP", RESTAURANT) == 10


def test_eta_is_never_below_one_minute():
    assert eta("PICKED_UP", CUSTOMER) == 1


@pytest.mark.parametrize("status", ["PLACED", "ACCEPTED", "DELIVERED", "CANCELLED"])
def test_no_eta_when_nobody_is_on_the_way(status):
    assert eta(status, RESTAURANT) is None


def test_no_eta_without_a_location():
    assert eta("PICKED_UP", None) is None
