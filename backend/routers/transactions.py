from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from auth import get_current_user_firebase_uid
from services.transaction_service import load_user_transactions
from Database import get_db
import Cache as cache
from Cache import json_serializer
import json
router = APIRouter(tags=["transactions"])

@router.get("/user/me/transactions")
async def get_user_transactions(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get user transaction data from Plaid connections"""
    # TEMPORARILY BYPASS CACHE FOR TESTING
    # Check cache first
    # transactions = await cache.get_cached_transactions(firebase_uid)
    # if transactions:
    #     return transactions
    # else:
    try:
        # Load real Plaid transaction data for user
        transaction_data = await load_user_transactions(firebase_uid, db)

        # Test JSON serializability before caching/returning
        try:
            json.dumps(transaction_data, default=json_serializer)
        except (TypeError, ValueError) as json_error:
            # Debug: Try to find the exact problematic object
            import traceback
            error_details = f"Transaction data not JSON serializable: {str(json_error)}\n"
            error_details += f"Traceback: {traceback.format_exc()}\n"
            error_details += f"Data type: {type(transaction_data)}\n"

            # Try to identify specific problematic fields
            if isinstance(transaction_data, dict):
                for key, value in transaction_data.items():
                    try:
                        json.dumps(value, default=json_serializer)
                    except:
                        error_details += f"Problematic key '{key}' with type {type(value)}\n"
                        if isinstance(value, list) and value:
                            error_details += f"First item in list type: {type(value[0])}\n"

            raise HTTPException(status_code=500, detail=error_details)

        # TEMPORARILY SKIP CACHING
        # Cache the results (now with proper JSON serialization)
        # await cache.set_cached_transactions(firebase_uid, transaction_data)

        # Final defensive serialization to ensure FastAPI can handle the response
        serialized_data = json.loads(json.dumps(transaction_data, default=json_serializer))

        # DEBUGGING: Log what we're actually returning
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"Returning transaction data types: {type(serialized_data)}")
        if serialized_data.get("added") and len(serialized_data["added"]) > 0:
            first_transaction = serialized_data["added"][0]
            logger.info(f"First transaction keys: {list(first_transaction.keys())}")
            for key, value in first_transaction.items():
                logger.info(f"  {key}: {type(value)} = {value}")

        return serialized_data
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error loading transaction data: {str(e)}")


