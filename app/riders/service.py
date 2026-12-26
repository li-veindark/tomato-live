"""Rider business logic.

TODO(you): accept an offer without double assignment or going over capacity (M4).
TODO(you): riders silent for 60 seconds go offline (M3).
"""

import time

from sqlalchemy import func, select

from app.models import Offer, OfferStatus
from app.redis_client import redis_client

LAST_SEEN = "last_seen"
LOCATIONS = "location"
OFFLINE_AFTER = 60

def save_location(rider_id, lat, lng):
    redis_client.geoadd(LOCATIONS, (lng, lat, str(rider_id)))
    redis_client.zadd(LAST_SEEN, {str(rider_id): time.time()})


def find_nearby_riders(lat, lng, radius_km):
    # 1. geosearch in LOCATIONS, sort="ASC" (nearest first)
    rider_ids = redis_client.geosearch(
        LOCATIONS,
        longitude=lng,
        latitude=lat,
        radius=radius_km,
        unit="km",
        sort="ASC",      # nearest first
    )
    # 2. For each id, get its time with zscore from LAST_SEEN
    #    Skip it if there's no time, or it's older than OFFLINE_AFTER

    online = []
    for rider_id in rider_ids:
        last_seen = redis_client.zscore(LAST_SEEN, rider_id)
        if last_seen is None or (time.time() - last_seen) > OFFLINE_AFTER:
            continue
        online.append(int(rider_id))

    return online
    


def get_open_offers(db, rider_id):
    # 1. Select offers for this rider that are PENDING
    #    and expires_at is later than func.now()

    offers = db.scalars(
        select(Offer).where(
            Offer.rider_id == rider_id,
            Offer.status == OfferStatus.PENDING,
            Offer.expires_at > func.now(),
        )
    ).all()
    # 2. Return a list like [{"offer_id": 5, "order_id": 42}]
    return [{"offer_id": offer.id, "order_id": offer.order_id} for offer in offers]
    