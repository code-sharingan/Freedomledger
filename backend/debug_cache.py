#!/usr/bin/env python3
"""
Debug script to inspect and clear Redis cache entries for transactions
"""
import asyncio
import redis.asyncio as redis
import os
import json
from dotenv import load_dotenv

# Load environment variables from .env.local
load_dotenv('.env.local')

async def debug_cache():
    redis_url = os.getenv("Redis_Url")
    if not redis_url:
        print("ERROR: Redis_Url environment variable not set")
        return
    
    try:
        redis_client = redis.from_url(redis_url, decode_responses=True)
        
        # Get all transaction cache keys
        keys = await redis_client.keys("transactions:*")
        print(f"Found {len(keys)} transaction cache entries:")
        
        for key in keys:
            data = await redis_client.get(key)
            if data:
                try:
                    parsed_data = json.loads(data)
                    added_count = len(parsed_data.get("added", []))
                    print(f"  {key}: {added_count} transactions in 'added' array")
                    
                    # Show first few transactions as sample
                    if added_count > 0:
                        sample_transactions = parsed_data["added"][:3]
                        for i, txn in enumerate(sample_transactions):
                            merchant = txn.get("merchant_name", "Unknown")
                            amount = txn.get("amount", 0)
                            date = txn.get("date", "Unknown")
                            print(f"    {i+1}. {merchant}: ${amount} on {date}")
                        if added_count > 3:
                            print(f"    ... and {added_count - 3} more")
                        
                except json.JSONDecodeError:
                    print(f"  ERROR {key}: Invalid JSON data")
        
        if keys:
            print(f"\nClearing {len(keys)} cache entries...")
            deleted = await redis_client.delete(*keys)
            print(f"Deleted {deleted} cache entries")
        else:
            print("No cache entries to clear")
            
        await redis_client.aclose()
        
    except Exception as e:
        print(f"ERROR accessing Redis: {e}")

if __name__ == "__main__":
    asyncio.run(debug_cache())