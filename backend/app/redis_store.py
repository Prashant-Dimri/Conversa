import logging

from app.config import settings

logger = logging.getLogger(__name__)


async def create_redis():
    # Import at startup so unit tests can import the app without a Redis server/client.
    try:
        from redis.asyncio import Redis
    except ImportError as exc:
        raise RuntimeError("Install the redis package to run the API") from exc
    client = Redis.from_url(settings.redis_url, decode_responses=True)
    await client.ping()
    return client


async def rate_limit(redis, key: str, limit: int, seconds: int) -> bool:
    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, seconds)
        return count <= limit
    except Exception:
        # Do not take the chat platform down during a Redis restart.
        logger.exception("Rate limiter unavailable; allowing the request temporarily")
        return True
