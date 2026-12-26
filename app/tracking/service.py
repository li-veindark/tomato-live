"""Tracking business logic.
"""
import logging
import redis
import math, json
import redis.asyncio as aioredis
from fastapi.concurrency import run_in_threadpool
from app.db import SessionLocal
from app.models import OrderStatus, Restaurant, Order
from app.orders.service import distance_km
from app.redis_client import redis_client
from app.config import get_settings

log = logging.getLogger("tracking")

async_redis = aioredis.from_url(get_settings().redis_url, decode_responses=True, max_connections=1000)

SPEED_KMH = 20
LOCATIONS = "location"

def get_eta(order, restaurant, place):
    """Minutes until delivery, or None if we can't say yet."""
    if place is None:
        return None

    lat, lng = place

    if order.status == OrderStatus.READY:
        distance = distance_km(lat,lng, restaurant.lat, restaurant.lng) + distance_km(restaurant.lat, restaurant.lng, order.delivery_lat, order.delivery_lng)
    elif order.status == OrderStatus.PICKED_UP:
        distance = distance_km(lat, lng, order.delivery_lat, order.delivery_lng)

    else:
        return None

    return max(1, math.ceil(distance/SPEED_KMH * 60))


def make_update(db, order):
    restaurant = db.get(Restaurant, order.restaurant_id)

    place = None
    if order.rider_id is not None:
        found = redis_client.geopos(LOCATIONS, str(order.rider_id))[0]
        if found:
            place = (found[1], found[0])      # lat, lng. Redis gives (lng, lat)

    return {
        "order_id": order.id,
        "status": order.status.value,               # as text
        "rider_id": order.rider_id,
        "rider_location": {"lat": place[0], "lng": place[1]} if place else None,
        "eta_minutes": get_eta(order, restaurant, place),
    }

def publish_update(db, order):
    try:
        redis_client.publish(f"order:{order.id}", json.dumps(make_update(db, order)))   # as JSON text
    except redis.RedisError:
        log.exception("could not send the update for order %s", order.id)


def load_update(order_id):
    with SessionLocal() as db:
        return make_update(db, db.get(Order, order_id))

async def event_stream(order_id):
    pubsub = async_redis.pubsub()
    await pubsub.subscribe(f"order:{order_id}")              # the same channel you publish to
    try:
        # Send where things stand right now
        update = await run_in_threadpool(load_update, order_id)
        yield f"data: {json.dumps(update)}\n\n"

        # Then send every change, until the order is finished
        while update["status"] not in ("DELIVERED", "CANCELLED"):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15)
            if message is None:
                yield ": still here\n\n"      # keeps the connection open
                continue
            update = json.loads(message["data"])
            yield f"data: {json.dumps(update)}\n\n" # same format as above
    finally:
        await pubsub.aclose()