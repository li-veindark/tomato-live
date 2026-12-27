"""Rate limits (bonus): 10 logins per email and 10 support questions per user, each minute.

Needs Postgres and Redis (docker compose up -d postgres redis); skipped if they are not running.
Nothing here waits a minute: the clock fixture moves the time instead.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
import redis

from app import rate_limit
from app.redis_client import redis_client

pytestmark = pytest.mark.usefixtures("own_redis_keys")  # skips if Redis is not running
LIMIT = 10


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """A clock that stands still, so a test never runs into the next minute by accident."""
    now = SimpleNamespace(seconds=60_000_000)
    monkeypatch.setattr(rate_limit, "time", SimpleNamespace(time=lambda: now.seconds))
    return now


@pytest.fixture
def ask(client):
    """Users without orders get a 404, so the AI is never called. Only the limit gives a 429."""

    def send(login):
        return client.post("/api/support/ask", json={"question": "hi"}, headers=login)

    return send


@pytest.fixture
def log_in(client):
    def send(email):
        return client.post("/api/auth/login", json={"email": email, "password": "wrong"})

    return send


@pytest.fixture
def email():
    return f"{uuid.uuid4().hex[:8]}@example.com"


def test_support_questions_are_limited_for_each_user(ask, new_user):
    (_, busy), (_, other) = new_user("CUSTOMER"), new_user("CUSTOMER")
    assert [ask(busy).status_code for _ in range(LIMIT + 1)] == [404] * LIMIT + [429]
    assert ask(other).status_code == 404


def test_logins_are_limited_for_each_email(log_in, email):
    assert [log_in(email).status_code for _ in range(LIMIT)] == [401] * LIMIT
    assert log_in(email).status_code == 429
    assert log_in(email.upper()).status_code == 429  # capitals are not a way around it
    assert log_in(f"other-{email}").status_code == 401


def test_a_new_minute_starts_from_zero(log_in, email, clock):
    for _ in range(LIMIT + 1):
        last = log_in(email)
    assert last.status_code == 429
    clock.seconds += 59
    assert log_in(email).status_code == 429
    clock.seconds += 1
    assert log_in(email).status_code == 401


def test_the_answer_says_when_to_try_again(log_in, email):
    for _ in range(LIMIT + 1):
        response = log_in(email)
    assert response.headers["retry-after"] == "60"
    assert response.json() == {
        "error": {
            "code": "TOO_MANY_REQUESTS",
            "message": "Too many requests, try again in a minute",
        }
    }


def test_requests_at_the_same_time_are_all_counted(ask, new_user):
    _, login = new_user("CUSTOMER")
    with ThreadPoolExecutor(20) as pool:
        codes = [r.status_code for r in pool.map(lambda _: ask(login), range(20))]
    assert codes.count(404) == LIMIT
    assert codes.count(429) == 20 - LIMIT


def test_rider_pings_are_not_limited(client, new_user):
    rider_id, login = new_user("RIDER")
    place = {"lat": 28.46, "lng": 77.03}
    codes = {
        client.post(f"/api/riders/{rider_id}/location", json=place, headers=login).status_code
        for _ in range(40)
    }
    assert codes == {200}


def test_old_counts_delete_themselves(monkeypatch, clock):
    monkeypatch.setattr(rate_limit, "redis_client", redis_client)  # the real key names
    name = f"test_{uuid.uuid4().hex[:8]}"
    rate_limit.check_rate_limit(name, 1, LIMIT)
    assert 0 < redis_client.ttl(f"rate:{name}:1:{clock.seconds // 60}") <= 120


def test_login_still_works_when_redis_is_down(log_in, email, monkeypatch):
    def broken(key):
        raise redis.ConnectionError("Redis is down")

    monkeypatch.setattr(rate_limit, "redis_client", SimpleNamespace(incr=broken))
    assert {log_in(email).status_code for _ in range(LIMIT + 5)} == {401}
