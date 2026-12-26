"""Dispatch logic (M4). Called by the worker, never from an HTTP request.
"""
from fastapi import HTTPException
from datetime import timedelta
from sqlalchemy import func, select
from app.models import Order, Offer, OrderStatus, OfferStatus, Restaurant, Rider, JobType, Job, OrderEvent
from app.riders.service import find_nearby_riders
from app.tracking.service import publish_update

OFFER_SECONDS = 30
RADIUS_KM = 3

def count_load(db, rider_id):
    # 1. Count this rider's orders that are READY or PICKED_UP
    active_orders = db.scalar(select(func.count()).select_from(Order).where(
            Order.rider_id == rider_id,
            Order.status.in_([OrderStatus.READY, OrderStatus.PICKED_UP]),
        )
    )
    # 2. Count this rider's PENDING offers
    open_offers = db.scalar(
        select(func.count()).select_from(Offer).where(
            Offer.rider_id == rider_id,
            Offer.status == OfferStatus.PENDING,
        )
    )
    # 3. Return the two added together
    return active_orders + open_offers
    


def dispatch_order(db, order_id):
    """True = this job is finished. False = no rider free, try again later."""
    # 1. Find the order and lock it
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())

    # 2. Not READY, or already has a rider? return True
    if order.status != OrderStatus.READY or order.rider_id != None:
        return True
    
    # 3. Already has a PENDING offer? return True
    offer = db.scalar(select(Offer).where(Offer.order_id == order_id, Offer.status == OfferStatus.PENDING,))
    if offer is not None:
        return True
    
    # 4. Find the restaurant, then find_nearby_riders around it
    restaurant = db.scalar(select(Restaurant).where(Restaurant.user_id == order.restaurant_id))
    rider_ids = find_nearby_riders(restaurant.lat, restaurant.lng, RADIUS_KM)

    # 5. Fewest offers for this order first, then nearest
    already_offered = db.scalars(select(Offer.rider_id).where(Offer.order_id == order_id)).all()
    rider_ids.sort(key=lambda r : already_offered.count(r))

    for rider_id in rider_ids:
        # 6. Lock this rider. Someone else has them? continue
        rider = db.scalar(
            select(Rider)
            .where(Rider.user_id == rider_id)
            .with_for_update(skip_locked=True)
        )

        if rider is None:
            continue

        # 7. count_load >= capacity? continue
        load = count_load(db, rider_id)
        if load >= rider.capacity:
            continue

        # 8. Add the Offer
        ends_at = func.now() + timedelta(seconds=OFFER_SECONDS)
        db.add(Offer(order_id=order_id, rider_id=rider_id, expires_at=ends_at))

        # 9. Add a Job: OFFER_TIMEOUT, to run when the offer ends
        db.add(Job(order_id=order_id, type=JobType.OFFER_TIMEOUT, run_at=ends_at))
        db.add(OrderEvent(order_id=order_id, event="OFFER_SENT",
                          details={"rider_id": rider_id}))
        return True

    return False



def expire_offer(db, order_id):
    # 1. Find the order and lock it
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())

    # 2. Find its offer that is PENDING and expires_at <= func.now()
    offer = db.scalar(select(Offer).where(
        Offer.order_id == order_id, 
        Offer.status == OfferStatus.PENDING,
        Offer.expires_at <= func.now(),
    ))

    # 3. None? return (the rider accepted, or it was cancelled)
    if order is None or offer is None:
        return
    
    # 4. Set the offer to EXPIRED
    offer.status = OfferStatus.EXPIRED

    # 5. Add an OrderEvent: "OFFER_EXPIRED", with the rider_id
    db.add(OrderEvent(order_id=order_id, event="OFFER_EXPIRED",
                              details={"rider_id": offer.rider_id}))
    
    # 6. Add a new DISPATCH job, so the next rider gets a turn
    db.add(Job(order_id=order_id, type=JobType.DISPATCH))



def accept_offer(db, rider_id, offer_id):
    # 1. Find the offer. Missing, or not this rider's? 404
    offer = db.scalar(select(Offer).where(Offer.id == offer_id))
    if offer is None or offer.rider_id != rider_id:
        raise HTTPException(status_code=404, detail="Offer not found")

    # 2. Lock the order
    order = db.scalar(select(Order).where(Order.id == offer.order_id).with_for_update())

    # 3. Lock the rider (no skip_locked: here we want to wait)
    rider = db.scalar(select(Rider).where(Rider.user_id == offer.rider_id).with_for_update())

    # 4. Read the offer again, now that we hold the locks
    db.refresh(offer)
    now = db.scalar(select(func.clock_timestamp()))

    # 5. Offer already ACCEPTED? return the order (the app retried)
    if offer.status == OfferStatus.ACCEPTED:
        return order
    
    # 6. Offer not PENDING, or expires_at <= now? 409
    if offer.status != OfferStatus.PENDING or offer.expires_at <= now:
        raise HTTPException(status_code=409, detail="Offer not Pending anymore")

    # 7. Order not READY, or it already has a rider? 409
    if order.status != OrderStatus.READY or order.rider_id is not None:
        raise HTTPException(status_code=409, detail="Order not ready or already assigned")
    
    # 8. Count his orders that are READY or PICKED_UP.
    order_cnt = db.scalar(select(func.count()).select_from(Order).where(
                Order.rider_id == rider_id,
                Order.status.in_([OrderStatus.READY, OrderStatus.PICKED_UP]),
            )
        )
    
    # At capacity? 409
    if order_cnt >= rider.capacity:
        raise HTTPException(status_code=409, detail="Rider capacity is Full")
    
    # 9. offer.status = ACCEPTED, order.rider_id = rider_id
    offer.status = OfferStatus.ACCEPTED
    order.rider_id = rider_id

    # 10. Add an OrderEvent: "OFFER_ACCEPTED". Commit, return the order
    db.add(OrderEvent(order_id=order.id, event="OFFER_ACCEPTED",
                                  details={"rider_id": offer.rider_id}))
    db.commit()
    publish_update(db, order)
    return order
    