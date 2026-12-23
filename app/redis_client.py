"""Shared Redis connection. Used for rider locations (M3) and live tracking (M5)."""

import redis

from app.config import get_settings

# from_url does not connect yet; the first command does.
redis_client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
