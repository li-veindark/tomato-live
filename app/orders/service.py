from math import asin, cos, radians, sin, sqrt

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.models import Order, OrderEvent, OrderStatus, Restaurant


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