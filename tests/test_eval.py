"""POST /api/eval/actors, the hook the judges use to create test users.

Skipped if Redis or Postgres is not running (docker compose up -d postgres redis).
"""

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import Restaurant, Rider, User
from app.riders import service

NEAR = {"lat": 12.97, "lng": 77.59}

pytestmark = pytest.mark.usefixtures("own_redis_keys")  # for every test in this file


@pytest.fixture
def eval_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "eval_enabled", True)


def test_creates_actors_in_the_shape_of_the_brief(client, Session, eval_on):
    body = {"riders": 3, "restaurants": 2, "customers": 1, "near": NEAR, "rider_capacity": 4}
    response = client.post("/api/eval/actors", json=body)
    assert response.status_code == 200
    data = response.json()

    assert set(data) == {"riders", "restaurants", "customers"}
    assert [len(data[k]) for k in ("riders", "restaurants", "customers")] == [3, 2, 1]
    assert all(set(r) == {"id", "token", "capacity"} for r in data["riders"])
    assert all(set(a) == {"id", "token"} for a in data["restaurants"] + data["customers"])

    # The rows really exist, with the right capacity and place
    with Session() as db:
        for r in data["riders"]:
            assert r["capacity"] == db.get(Rider, r["id"]).capacity == 4
        for r in data["restaurants"]:
            place = db.get(Restaurant, r["id"])
            assert place.lat == pytest.approx(NEAR["lat"], abs=0.01)
            assert place.lng == pytest.approx(NEAR["lng"], abs=0.01)

    # The riders are online and close by
    nearby = service.find_nearby_riders(NEAR["lat"], NEAR["lng"], 3)
    assert set(nearby) == {r["id"] for r in data["riders"]}


def test_every_token_logs_in_as_the_right_user(client, eval_on):
    data = client.post("/api/eval/actors", json={"riders": 1, "restaurants": 1, "customers": 1}).json()
    for group, role in [("riders", "RIDER"), ("restaurants", "RESTAURANT"), ("customers", "CUSTOMER")]:
        actor = data[group][0]
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {actor['token']}"})
        assert (me.json()["id"], me.json()["role"]) == (actor["id"], role)


def test_bad_body_is_422(client, eval_on):
    assert client.post("/api/eval/actors", json={"riders": -1}).status_code == 422


def test_turned_off_is_404_and_creates_nobody(client, Session, monkeypatch):
    monkeypatch.setattr(get_settings(), "eval_enabled", False)

    def count_users():
        with Session() as db:
            return db.scalar(select(func.count()).select_from(User))

    before = count_users()
    assert client.post("/api/eval/actors", json={"riders": 1}).status_code == 404
    assert count_users() == before
