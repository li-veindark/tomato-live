"""AI support logic.
"""
from sqlalchemy import select
from app.models import OrderStatus, OrderEvent
from app.orders.service import get_order_for_user
from app.tracking.service import make_update
from datetime import datetime, timezone
from app.support.ai import STATUSES, ask_ai


REASONS = {
    "ON_TIME": "It is on time so far.",
    "SLOW_KITCHEN": "The restaurant is taking longer than usual.",
    "WAITING_FOR_PAYMENT" : "This order is still waiting for payments.",
    "RESTAURANT_NOT_RESPONDING": "The restaurant is not responding at the moment.",
    "NO_RIDER_AVAILABLE": "No rider is available at the moment to pick up.",
    "RIDER_LATE_TO_PICKUP" : "The rider is taking longer than usual to reach the restaurant.",
    "RIDER_DELAYED" : "The delivery is taking longer than usual."
    }

def get_order(db, user, order_id):
    """Tool 1: where is the order now?"""
    order = get_order_for_user(db, order_id, user)
    return make_update(db, order)  


def get_order_timeline(db, user, order_id):
    """Tool 2: what has happened so far?"""

    order = get_order_for_user(db, order_id, user)
    events = db.scalars(
        select(OrderEvent)
        .where(OrderEvent.order_id == order_id)
        .order_by(OrderEvent.id)
    ).all()
    return [{"event": e.event, "time": e.created_at.isoformat()} for e in events]



def classify_delay(order, minutes):
    """Why is it late? minutes = time since its last change."""
    if order.status in (OrderStatus.DELIVERED, OrderStatus.CANCELLED):
        return "ORDER_FINISHED"
    if order.status == OrderStatus.PLACED and order.paid_at is None:
        return "WAITING_FOR_PAYMENT"
    if order.status == OrderStatus.PLACED and minutes > 5:
        return "RESTAURANT_NOT_RESPONDING"
    if order.status == OrderStatus.ACCEPTED and minutes > 20:
        return "SLOW_KITCHEN" 
    if order.status == OrderStatus.READY and order.rider_id is None and minutes > 2:
        return "NO_RIDER_AVAILABLE"
    if order.status == OrderStatus.READY  and order.rider_id is not None and minutes > 10:
        return "RIDER_LATE_TO_PICKUP"    
    if order.status == OrderStatus.PICKED_UP and minutes > 30:
        return "RIDER_DELAYED"
    
    return "ON_TIME"



def minutes_waiting(order, timeline):
    """Minutes since the order entered its current stage."""
    stage = order.status.value
    if order.status == OrderStatus.PLACED and order.paid_at is not None:
        stage = "PAID"
    if order.status == OrderStatus.READY and order.rider_id is not None:
        stage = "OFFER_ACCEPTED"

    times = [e["time"] for e in timeline if e["event"] == stage]
    if not times:
        return 0
    started = datetime.fromisoformat(times[-1])
    return (datetime.now(timezone.utc) - started).total_seconds() / 60


def plain_answer(facts, reason):
    """The answer we use if the AI fails."""
    text = f"Your order {facts['order_id']} is {facts['status']}."
    if facts["eta_minutes"] is not None:
        text += f" Your order will be delivered to you in {facts["eta_minutes"]} minutes."

    if reason in REASONS:
        text += " " + REASONS[reason]

    return text

def answer_question(db, user, order_id, question):
    # 1. facts = get_order(...), timeline = get_order_timeline(...)
    facts = get_order(db, user, order_id)
    timeline = get_order_timeline(db, user, order_id)
    order = get_order_for_user(db, order_id, user)
    reason = classify_delay(order, minutes_waiting(order, timeline))
    facts["delay_reason"] = REASONS.get(reason, "The order is finished.")
    db.close()

    # 2. Ask the AI
    text = ask_ai(question, {
        "get_order": lambda: facts,
        "get_order_timeline": lambda: timeline,
    })

    # 3. Don't trust it blindly
    wrong_status = text and any(s in text for s in STATUSES - {facts["status"]})
    if not text or facts["status"] not in text or wrong_status:
        text = plain_answer(facts, reason)

    # 4. Send it back
    return {
        "answer": text,
        "order_id": order_id,
        "status": facts["status"],
        "delay_reason": reason,
    }