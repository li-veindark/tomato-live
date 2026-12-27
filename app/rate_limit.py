"""Rate limiting: only so many requests per person per minute, counted in Redis."""

import time
import logging
import redis
from fastapi import HTTPException
from app.redis_client import redis_client

log = logging.getLogger("rate_limit")

def check_rate_limit(name, who, limit, seconds=60):
    # 1. Every minute gets its own key, so the count starts again from 0
    key = f"rate:{name}:{who}:{int(time.time() // seconds)}"

    # 2. Add 1. If Redis is down, let the request through"
    try:
        count = redis_client.incr(key)
        if count == 1:
            redis_client.expire(key, seconds * 2)
    except redis.RedisError:
        log.exception("could not check the rate limit")
        return 

    # 4. Too many? Stop here
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests, try again in a minute",
            headers={"Retry-After": str(seconds)},
        )