"""Dispatch logic (M4). Called by the worker, never from an HTTP request.

TODO(you): DISPATCH job: find the nearest available rider in a radius and create an offer.
TODO(you): OFFER_TIMEOUT job: after 30 seconds, expire the offer and move to the next rider.
TODO(you): safe under parallel workers: never two riders for one order,
           never more than capacity for one rider.
"""
