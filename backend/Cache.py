import redis.asyncio as redis
import os
import json
from datetime import datetime, date
from decimal import Decimal

redis_url = os.getenv("Redis_Url")
redis_client = redis.from_url( redis_url,decode_responses=True)

def json_serializer(obj):
    """Custom JSON encoder for non-serializable objects"""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    elif isinstance(obj, Decimal):
        return float(obj)
    raise TypeError(f"Object {obj} of type {type(obj)} is not JSON serializable")

async def get_cached_transactions(user_id: str) -> dict | None:
    data = await redis_client.get(f"transactions:{user_id}")
    return json.loads(data) if data else None

async def set_cached_transactions(user_id: str, data: dict, ttl_seconds: int = 3600):
    await redis_client.set(f"transactions:{user_id}", json.dumps(data, default=json_serializer), ex=ttl_seconds)