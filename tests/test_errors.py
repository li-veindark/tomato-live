"""Every error has the same shape (M1): {"error": {"code": "...", "message": "..."}}

Needs Postgres (docker compose up -d postgres); skipped if it is not running.
"""

import pytest

from app.db import get_db
from app.main import app

ORDER = {"restaurant_id": 999_999, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 250}


def check(response, status, code, message):
    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": message}}


def test_not_logged_in(client):
    check(client.get("/api/auth/me"), 401, "UNAUTHORIZED", "No token found.")


def test_wrong_role(client, new_user):
    _, rider = new_user("RIDER")
    response = client.post("/api/orders", json=ORDER, headers=rider | {"Idempotency-Key": "a"})
    check(response, 403, "FORBIDDEN", "You are not allowed to do this")


def test_not_found(client, new_user):
    _, customer = new_user("CUSTOMER")
    response = client.get("/api/orders/999999", headers=customer)
    check(response, 404, "NOT_FOUND", "Order not found")


def test_unknown_page(client):
    check(client.get("/nope"), 404, "NOT_FOUND", "Not Found")


def test_wrong_method_still_says_what_is_allowed(client):
    response = client.delete("/health")
    check(response, 405, "METHOD_NOT_ALLOWED", "Method Not Allowed")
    assert response.headers["allow"] == "GET"


def test_conflict(client, new_user):
    customer_id, customer = new_user("CUSTOMER")
    restaurant_id, _ = new_user("RESTAURANT")
    body, login = ORDER | {"restaurant_id": restaurant_id}, customer | {"Idempotency-Key": "a"}
    assert client.post("/api/orders", json=body, headers=login).status_code == 201

    response = client.post("/api/orders", json=body | {"total": 1}, headers=login)
    check(response, 409, "CONFLICT", "This key was already used for a different order")


@pytest.mark.parametrize(
    "body, key, message",
    [
        (ORDER, None, "header.idempotency-key: Field required"),
        ({**ORDER, "total": 0}, "a", "body.total: Input should be greater than 0"),
        ({}, "a", "body.restaurant_id: Field required"),  # only the first problem is named
    ],
)
def test_invalid_input_names_the_field(client, new_user, body, key, message):
    _, customer = new_user("CUSTOMER")
    headers = customer | ({"Idempotency-Key": key} if key else {})
    check(client.post("/api/orders", json=body, headers=headers), 422, "INVALID_INPUT", message)


def test_broken_json(client):
    response = client.post(
        "/api/auth/login", content="{oops", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


def test_a_crash_does_not_leak_details(client, monkeypatch):
    def broken():
        raise RuntimeError("a secret")

    monkeypatch.setitem(app.dependency_overrides, get_db, broken)
    check(client.get("/api/auth/me"), 500, "SERVER_ERROR", "Something went wrong")
