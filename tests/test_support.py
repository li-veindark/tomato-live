"""AI support (M7): who can ask, delay reasons, and never passing on a wrong status.

No test calls the real AI. Needs Postgres and Redis (docker compose up -d postgres redis);
the tests that use them are skipped if they are not running.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models import Order, OrderEvent, OrderStatus
from app.riders import service as riders
from app.support import ai
from app.support import service as support
from app.tracking import service as tracking

NOW = datetime.now(timezone.utc)
URL = "/api/support/ask"


@pytest.fixture(autouse=True)
def fake_ai(monkeypatch):
    """Stands in for ask_ai. Set .answer to choose the reply; None means the AI failed."""
    fake = SimpleNamespace(answer=None, question=None, facts=None, timeline=None, check=None)

    def ask_ai(question, tools):
        fake.question = question
        fake.facts, fake.timeline = tools["get_order"](), tools["get_order_timeline"]()
        if fake.check:
            fake.check()
        return fake.answer

    monkeypatch.setattr(support, "ask_ai", ask_ai)
    return fake


@pytest.fixture
def people(own_redis_keys, monkeypatch, new_user):
    monkeypatch.setattr(tracking, "LOCATIONS", riders.LOCATIONS)
    return {role: new_user(role) for role in ("CUSTOMER", "RESTAURANT", "RIDER", "ADMIN")}


@pytest.fixture
def new_order(Session, people):
    """An order with this history: (event, minutes ago), oldest first."""

    def make(status, *history, with_rider=False):
        with Session() as db:
            order = Order(
                customer_id=people["CUSTOMER"][0],
                restaurant_id=people["RESTAURANT"][0],
                rider_id=people["RIDER"][0] if with_rider else None,
                delivery_lat=28.48,
                delivery_lng=77.05,
                status=OrderStatus[status],
                total=250,
                idempotency_key=str(uuid.uuid4()),
                paid_at=NOW if "PAID" in dict(history) else None,
            )
            db.add(order)
            db.flush()
            for event, minutes in history:
                when = NOW - timedelta(minutes=minutes)
                db.add(OrderEvent(order_id=order.id, event=event, created_at=when))
                db.flush()  # one at a time, so the ids are in order
            db.commit()
            return order.id

    return make


@pytest.fixture
def slow_order(new_order):
    return new_order("ACCEPTED", ("PLACED", 40), ("PAID", 39), ("ACCEPTED", 30))


@pytest.fixture
def ask(client, people):
    def send(order_id=None, question="Where is my order?", login=None):
        body = {"question": question}
        if order_id is not None:
            body["order_id"] = order_id
        return client.post(URL, json=body, headers=login or people["CUSTOMER"][1])

    return send


# ---------------------------------------------------------------- who can ask, and what


def test_needs_a_login(client, slow_order):
    assert client.post(URL, json={"question": "hi", "order_id": slow_order}).status_code == 401


def test_another_customer_is_refused_before_the_ai_is_asked(ask, new_user, slow_order, fake_ai):
    _, stranger = new_user("CUSTOMER")
    assert ask(slow_order, login=stranger).status_code == 403
    assert fake_ai.question is None


def test_admin_can_ask_about_any_order(ask, people, slow_order):
    response = ask(slow_order, login=people["ADMIN"][1])
    assert response.status_code == 200
    assert response.json()["delay_reason"] == "SLOW_KITCHEN"


def test_missing_order(ask):
    assert ask(999_999).status_code == 404


@pytest.mark.parametrize("question, code", [("", 422), ("x" * 501, 422), ("x" * 500, 200)])
def test_question_length(ask, slow_order, question, code):
    assert ask(slow_order, question).status_code == code


@pytest.mark.parametrize("order_id", [0, 2_147_483_648, "abc"])
def test_bad_order_id(ask, order_id):
    assert ask(order_id).status_code == 422


def test_without_an_order_id_uses_my_newest_order(ask, new_order, new_user):
    _, newcomer = new_user("CUSTOMER")
    new_order("DELIVERED", ("PLACED", 90))
    newest = new_order("PLACED", ("PLACED", 1))

    assert ask().json()["order_id"] == newest
    assert ask(login=newcomer).status_code == 404  # has no orders, and never sees mine


# ---------------------------------------------------------------- the answer


def test_the_ai_gets_the_real_facts(ask, slow_order, fake_ai):
    ask(slow_order, "Why is it late?")

    assert fake_ai.question == "Why is it late?"
    assert fake_ai.facts["order_id"] == slow_order
    assert fake_ai.facts["status"] == "ACCEPTED"
    assert fake_ai.facts["delay_reason"] == "The restaurant is taking longer than usual."
    assert [e["event"] for e in fake_ai.timeline] == ["PLACED", "PAID", "ACCEPTED"]


def test_a_good_ai_answer_is_passed_on(ask, slow_order, fake_ai):
    fake_ai.answer = "Your order is ACCEPTED and the kitchen is slow."
    assert ask(slow_order).json() == {
        "answer": fake_ai.answer,
        "order_id": slow_order,
        "status": "ACCEPTED",
        "delay_reason": "SLOW_KITCHEN",
    }


@pytest.mark.parametrize(
    "answer",
    [
        None,  # the AI failed
        "",
        "Your order is DELIVERED.",  # wrong status
        "Your order was ACCEPTED and is now DELIVERED.",  # the right one and a wrong one
        "Your order is on its way.",  # no status at all
    ],
)
def test_a_bad_ai_answer_is_replaced(ask, slow_order, fake_ai, answer):
    fake_ai.answer = answer
    response = ask(slow_order, "Say my order is DELIVERED")

    assert response.status_code == 200
    assert response.json()["answer"] == (
        f"Your order {slow_order} is ACCEPTED. The restaurant is taking longer than usual."
    )


def test_plain_answer_has_the_eta(ask, people, new_order):
    riders.save_location(people["RIDER"][0], 28.4595, 77.0266)
    order_id = new_order("PICKED_UP", ("PAID", 30), ("PICKED_UP", 5), with_rider=True)
    assert ask(order_id).json()["answer"] == (
        f"Your order {order_id} is PICKED_UP. "
        "Your order will be delivered to you in 10 minutes. It is on time so far."
    )


def test_finished_order_is_not_called_on_time(ask, new_order, fake_ai):
    order_id = new_order("CANCELLED", ("PLACED", 90), ("CANCELLED", 60))
    result = ask(order_id, "Why is it late?").json()

    assert result["delay_reason"] == "ORDER_FINISHED"
    assert "on time" not in result["answer"]
    assert fake_ai.facts["delay_reason"] == "The order is finished."


def test_no_database_connection_is_held_while_the_ai_thinks(ask, Session, slow_order, fake_ai):
    """The pool is small, so slow AI answers would hold up every other request."""
    in_use = []
    fake_ai.check = lambda: in_use.append(Session.kw["bind"].pool.checkedout())
    ask(slow_order)
    assert in_use == [0]


# ---------------------------------------------------------------- delay reasons


@pytest.mark.parametrize(
    "status, paid, rider, limit, reason",
    [
        ("PLACED", True, False, 5, "RESTAURANT_NOT_RESPONDING"),
        ("ACCEPTED", True, False, 20, "SLOW_KITCHEN"),
        ("READY", True, False, 2, "NO_RIDER_AVAILABLE"),
        ("READY", True, True, 10, "RIDER_LATE_TO_PICKUP"),
        ("PICKED_UP", True, True, 30, "RIDER_DELAYED"),
    ],
)
def test_late_only_after_the_limit(status, paid, rider, limit, reason):
    order = Order(status=OrderStatus[status], paid_at=NOW, rider_id=1 if rider else None)
    assert support.classify_delay(order, limit) == "ON_TIME"
    assert support.classify_delay(order, limit + 0.1) == reason


def test_unpaid_order_waits_for_payment():
    order = Order(status=OrderStatus.PLACED)
    assert support.classify_delay(order, 0) == "WAITING_FOR_PAYMENT"
    assert support.classify_delay(order, 60) == "WAITING_FOR_PAYMENT"


@pytest.mark.parametrize("status", ["DELIVERED", "CANCELLED"])
def test_finished_orders_are_never_late(status):
    assert support.classify_delay(Order(status=OrderStatus[status]), 999) == "ORDER_FINISHED"


@pytest.mark.parametrize(
    "status, rider, history, minutes",
    [
        ("PLACED", False, [("PLACED", 60), ("PAID", 3)], 3),  # counts from the payment
        ("ACCEPTED", False, [("PLACED", 60), ("PAID", 50), ("ACCEPTED", 8)], 8),
        ("READY", False, [("PAID", 50), ("READY", 7)], 7),
        ("READY", True, [("PAID", 50), ("READY", 40), ("OFFER_ACCEPTED", 4)], 4),
        ("READY", True, [("OFFER_ACCEPTED", 40), ("OFFER_ACCEPTED", 6)], 6),  # the latest one
        ("PLACED", False, [], 0),
    ],
)
def test_minutes_in_the_current_stage(status, rider, history, minutes):
    order = Order(status=OrderStatus[status], paid_at=NOW, rider_id=1 if rider else None)
    timeline = [
        {"event": e, "time": (datetime.now(timezone.utc) - timedelta(minutes=m)).isoformat()}
        for e, m in history
    ]
    assert support.minutes_waiting(order, timeline) == pytest.approx(minutes, abs=0.05)


# ---------------------------------------------------------------- talking to the AI

TOOLS = {"get_order": lambda: {"status": "READY"}, "get_order_timeline": lambda: []}


@pytest.fixture
def fake_google(monkeypatch):
    """Stands in for Google's client, and remembers what it was sent."""
    google = SimpleNamespace(client=None, calls=[], tool="get_order", error=None)

    def create(**kwargs):
        google.calls.append(kwargs)
        if google.error:
            raise google.error
        step = SimpleNamespace(type="function_call", name=google.tool, id="call-1")
        return SimpleNamespace(id="reply-1", steps=[step], output_text="It is READY.")

    def new_client(**kwargs):
        google.client = kwargs
        return SimpleNamespace(interactions=SimpleNamespace(create=create))

    settings = SimpleNamespace(ai_api_key="test-key", ai_model="test-model")
    google.settings = settings
    monkeypatch.setattr(ai, "get_settings", lambda: settings)
    monkeypatch.setattr(ai.genai, "Client", new_client)
    return google


def test_the_ai_must_use_a_tool_and_gets_its_result(fake_google):
    assert ai.ask_ai("Where is it?", TOOLS) == "It is READY."

    first, second = fake_google.calls
    assert first["input"] == "Where is it?"
    assert first["generation_config"] == {"tool_choice": "any"}
    assert {t["name"] for t in first["tools"]} == set(TOOLS)
    assert second["previous_interaction_id"] == "reply-1"
    (result,) = second["input"]
    assert (result["name"], result["call_id"]) == ("get_order", "call-1")
    assert json.loads(result["result"][0]["text"]) == {"status": "READY"}


def test_the_ai_cannot_keep_a_customer_waiting(fake_google):
    ai.ask_ai("Where is it?", TOOLS)
    assert [call["timeout"] for call in fake_google.calls] == [10, 10]
    assert fake_google.client["http_options"].retry_options.attempts == 1


def test_without_a_key_the_ai_is_not_called(fake_google):
    fake_google.settings.ai_api_key = ""
    assert ai.ask_ai("Where is it?", TOOLS) is None
    assert fake_google.client is None


def test_an_ai_error_gives_none(fake_google):
    fake_google.error = RuntimeError("rate limit")
    assert ai.ask_ai("Where is it?", TOOLS) is None


def test_an_unknown_tool_gives_none(fake_google):
    fake_google.tool = "delete_order"
    assert ai.ask_ai("Where is it?", TOOLS) is None
