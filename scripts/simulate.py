"""Simulator (G2): 200 orders and 100 moving riders, all through the real API.

Usage: python -m scripts.simulate [number of orders, default 200]
Needs the API and at least one worker running, with EVAL_ENABLED=true.
Set API_URL to test another address. It must use the same PAYMENT_WEBHOOK_SECRET.
"""

import hashlib
import hmac
import json
import os
import random
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.config import get_settings

API = os.environ.get("API_URL", "http://localhost:8000")
LAT, LNG = 28.4595, 77.0266
RIDERS, RESTAURANTS = 100, 10
ORDERS = int(sys.argv[1]) if len(sys.argv) > 1 else 200
CAPACITY = 2
MAX_SECONDS = 240

# The server closes connections that sit idle for 5 seconds, so we drop ours after 2
limits = httpx.Limits(max_connections=50, keepalive_expiry=2)
http = httpx.Client(base_url=API, timeout=30, limits=limits)
lock = threading.Lock()
accepted = Counter()  # order_id -> how many riders were given it
carrying = Counter()  # rider_id -> how many orders they hold right now
most_carried = Counter()  # rider_id -> the most they ever held
delivered = set()
errors = Counter()  # any answer we did not expect
done = threading.Event()  # tells the riders to stop


def call(method, path, actor=None, headers=None, **kwargs):
    headers = dict(headers or {})
    if actor:
        headers["Authorization"] = f"Bearer {actor['token']}"

    for tries_left in (2, 1, 0):
        try:
            response = http.request(method, path, headers=headers, **kwargs)
            break
        except httpx.TransportError:  # the network failed, not the app: send it again
            if not tries_left:
                raise
            time.sleep(0.5)
            
    # A 409 is normal here: an offer can run out just before it is accepted
    if response.status_code >= 400 and response.status_code != 409:
        with lock:
            errors[f"{response.status_code} {response.text[:80]}"] += 1
    return response


def pay(order_id, total):
    """Pretend to be the payment provider: send a signed webhook."""
    body = json.dumps(
        {
            "id": f"evt_sim_{uuid.uuid4().hex}",
            "type": "payment.succeeded",
            "data": {"order_id": order_id, "amount": total},
        }
    ).encode()
    t = str(int(time.time()))
    secret = get_settings().payment_webhook_secret.encode()
    v1 = hmac.new(secret, t.encode() + b"." + body, hashlib.sha256).hexdigest()
    call("POST", "/api/payments/webhook", content=body,
         headers={"X-Signature": f"t={t},v1={v1}"})


def run_order(customer, restaurant):
    """One customer orders and pays, then the restaurant cooks it."""
    order = call(
        "POST", "/api/orders", customer,
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json={
            "restaurant_id": restaurant["id"],
            "delivery_lat": LAT,
            "delivery_lng": LNG,
            "total": 250,
        },
    ).json()
    order_id = order["id"]
    pay(order_id, 250)
    for status in ("ACCEPTED", "READY"):
        call("POST", f"/api/orders/{order_id}/status", restaurant, json={"status": status})
    return order_id


def run_rider(rider):
    """One rider: move, look for offers, accept them and deliver them."""
    rider_id = rider["id"]
    while not done.is_set():
        # 1. Move a little, and tell the server
        place = {
            "lat": LAT + random.uniform(-0.005, 0.005),
            "lng": LNG + random.uniform(-0.005, 0.005),
        }
        call("POST", f"/api/riders/{rider_id}/location", rider, json=place)

        # 2. Accept every open offer
        mine = []
        offers = call("GET", f"/api/riders/{rider_id}/offers", rider).json()["offers"]
        for offer in offers:
            path = f"/api/riders/{rider_id}/offers/{offer['offer_id']}/accept"
            if call("POST", path, rider).status_code == 200:
                mine.append(offer["order_id"])
                with lock:
                    accepted[offer["order_id"]] += 1
                    carrying[rider_id] += 1
                    most_carried[rider_id] = max(most_carried[rider_id], carrying[rider_id])

        # 3. Deliver what we accepted
        for order_id in mine:
            for status in ("PICKED_UP", "DELIVERED"):
                time.sleep(0.5)
                call("POST", f"/api/orders/{order_id}/status", rider, json={"status": status})
            with lock:
                carrying[rider_id] -= 1
                delivered.add(order_id)
        time.sleep(2)


def main():
    response = call("POST", "/api/eval/actors", json={
        "riders": RIDERS, "restaurants": RESTAURANTS, "customers": ORDERS,
        "near": {"lat": LAT, "lng": LNG}, "rider_capacity": CAPACITY,
    })
    if response.status_code != 200:
        sys.exit(f"Could not create test users: {response.status_code} {response.text}")
    actors = response.json()
    print(f"{RIDERS} riders are moving, {ORDERS} orders are coming in...")

    started = time.time()
    riders = [threading.Thread(target=run_rider, args=(r,), daemon=True) for r in actors["riders"]]
    for thread in riders:
        thread.start()

    with ThreadPoolExecutor(20) as pool:
        restaurants = [actors["restaurants"][i % RESTAURANTS] for i in range(ORDERS)]
        order_ids = set(pool.map(run_order, actors["customers"], restaurants))
    print(f"All {len(order_ids)} orders placed after {time.time() - started:.0f}s")

    while not order_ids <= delivered and time.time() - started < MAX_SECONDS:
        time.sleep(2)
        print(f"  delivered {len(order_ids & delivered)}/{len(order_ids)}")
    seconds = time.time() - started
    done.set()
    for thread in riders:
        thread.join(timeout=10)

    print("\nResult")
    twice = sum(1 for order_id in order_ids if accepted[order_id] > 1)
    over = sum(1 for count in most_carried.values() if count > CAPACITY)
    print(f"  Delivered:                {len(order_ids & delivered)}/{len(order_ids)} in {seconds:.0f}s")
    print(f"  Orders given to 2 riders: {twice}")
    print(f"  Riders over capacity:     {over}")
    print(f"  Unexpected errors:        {sum(errors.values())}")
    for text, count in errors.most_common(5):
        print(f"    {count} x {text}")
    ok = order_ids <= delivered and not twice and not over and not errors
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()