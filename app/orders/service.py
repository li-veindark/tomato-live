from math import asin, cos, radians, sin, sqrt

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.models import Order, OrderEvent, OrderStatus, OfferStatus, JobType, Restaurant, Job, Offer


#(from, to): roles that can do it
TRANSITIONS = {
    (OrderStatus.PLACED, OrderStatus.ACCEPTED): {"RESTAURANT"},
    (OrderStatus.ACCEPTED, OrderStatus.READY ) : {"RESTAURANT"},
    (OrderStatus.READY, OrderStatus.PICKED_UP) : {"RIDER"},
    (OrderStatus.PICKED_UP, OrderStatus.DELIVERED) : {"RIDER"},
    (OrderStatus.PLACED, OrderStatus.CANCELLED) : {"CUSTOMER", "RESTAURANT", "ADMIN"},
    (OrderStatus.ACCEPTED, OrderStatus.CANCELLED) : {"RESTAURANT", "ADMIN"},
    (OrderStatus.READY, OrderStatus.CANCELLED) : {"ADMIN"}
}


def distance_km(lat1, lng1, lat2, lng2) -> float:
    """Straight-line distance between two points on Earth (haversine formula)."""
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * asin(sqrt(a))


def find_existing_order(db, customer_id, key, body):
    """Return the order already saved with this key, or None if the key is new."""
    order = db.scalar(
        select(Order).where(
            Order.customer_id == customer_id,
            Order.idempotency_key == key,
        )
    )
    if order is None:
        return None

    same_body = (
        order.restaurant_id == body.restaurant_id
        and order.delivery_lat == body.delivery_lat
        and order.delivery_lng == body.delivery_lng
        and order.total == body.total
    )
    if not same_body:
        raise HTTPException(
            status_code=409, detail="This key was already used for a different order"
        )
    return order


def place_order(db, customer_id, key, body):
    # 1. Is this a retry? Give back the first order
    existing = find_existing_order(db, customer_id, key, body)
    if existing:
        return existing

    # 2. Can this restaurant take the order?
    restaurant = db.get(Restaurant, body.restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    if not restaurant.is_open:
        raise HTTPException(status_code=409, detail="Restaurant is closed")

    km = distance_km(restaurant.lat, restaurant.lng, body.delivery_lat, body.delivery_lng)
    if km > get_settings().max_delivery_km:
        raise HTTPException(status_code=422, detail="Address is too far to deliver")

    # 3. Save the order and its first event together
    order = Order(
        customer_id=customer_id,
        restaurant_id=body.restaurant_id,
        delivery_lat=body.delivery_lat,
        delivery_lng=body.delivery_lng,
        total=body.total,
        idempotency_key=key,
        status=OrderStatus.PLACED,
    )
    try:
        db.add(order)
        db.flush()  # sends the order to Postgres, so we get order.id
        db.add(OrderEvent(order_id=order.id, event="PLACED"))
        db.commit()
    except IntegrityError:
        # 4. Another request with the same key saved first
        db.rollback()
        existing = find_existing_order(db, customer_id, key, body)
        if existing is None:
            raise  # it was some other database problem
        return existing
    return order


def get_order_for_user(db, order_id, user):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    is_admin = user.user_role.value == "ADMIN"
    is_part_of_order = user.id in (order.customer_id, order.restaurant_id, order.rider_id)
    if not is_admin and not is_part_of_order:
        raise HTTPException(status_code=403, detail="This is not your order")
    return order


def change_status(db, order_id, user, new_status):
    role = user.user_role.value

    # 1. Find the order and lock it. Missing? 404
    order = db.scalar(
        select(Order).where(Order.id==order_id).with_for_update()
    )

    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    # 2. Not part of this order, and not an admin? 403
    is_admin = role == "ADMIN"
    is_part_of_order = user.id in (order.customer_id, order.restaurant_id, order.rider_id)
    if not is_admin and not is_part_of_order:
        raise HTTPException(status_code=403, detail="This is not your order")

    # 3. Is this move in the table? No? 409
    allowed_roles = TRANSITIONS.get((order.status, new_status))
    if not allowed_roles:
        raise HTTPException(status_code=409, detail=f"Cannot go from {order.status.value} to {new_status.value}")

    # 4. Is this role in allowed_roles? No? 403
    if role not in allowed_roles:
        raise HTTPException(status_code=403, detail="Your role cannot make this change")

    # 5. Moving to ACCEPTED, but not paid yet? 409
    if new_status == OrderStatus.ACCEPTED and order.paid_at is None:
        raise HTTPException(status_code=409, detail="This order has not been paid yet")

    old_status = order.status.value
    order.status = new_status

    # 7. Food is ready: leave a job for the worker
    if new_status == OrderStatus.READY:
        db.add(Job(order_id = order_id, type = JobType.DISPATCH))

    # 8. Cancelled: close the open offer, and note a refund if they paid
    if new_status == OrderStatus.CANCELLED:
        offer = db.scalar(
            select(Offer).where(Offer.order_id == order_id, Offer.status == OfferStatus.PENDING)
        )
        if offer:
            offer.status = OfferStatus.EXPIRED
        if order.paid_at is not None:
            db.add(OrderEvent(order_id = order_id, event = "REFUND_NEEDED", details={"amount": str(order.total)}))

    # 9. Write it in the history, and save everything
    db.add(OrderEvent(order_id = order_id, event = order.status.value, details = {"from": old_status, "to": new_status.value, "by": role}))
    db.commit()

    from app.tracking.service import publish_update
    publish_update(db, order)
    # 10. Return the order
    return order
    