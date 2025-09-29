from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from datetime import datetime, timedelta, date
from decimal import Decimal
import json
import logging
from frivolous import frivolous_classifier as fc
from plaid.model.transactions_get_request import TransactionsGetRequest
from plaid.model.transactions_get_request_options import TransactionsGetRequestOptions
from plaid.exceptions import ApiException as PlaidError
from plaid_client import client
from Models import PlaidTokens
from Database import get_db
from token_encryption import decrypt_plaid_token, is_token_encrypted

# Configure logging
logger = logging.getLogger(__name__)

def make_json_serializable(obj):
    """
    Recursively convert non-JSON-serializable objects to JSON-serializable ones.
    Handles datetime, date, Decimal, and nested dictionaries/lists.
    """
    try:
        # Test if object is already JSON serializable
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        pass

    if obj is None:
        return None
    elif isinstance(obj, (datetime, date)):
        return obj.isoformat()
    elif isinstance(obj, Decimal):
        return float(obj)
    elif isinstance(obj, dict):
        return {str(key): make_json_serializable(value) for key, value in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [make_json_serializable(item) for item in obj]
    elif isinstance(obj, (int, float, str, bool)):
        return obj
    elif hasattr(obj, 'isoformat'):  # Any datetime-like object
        return obj.isoformat()
    elif hasattr(obj, '__dict__'):
        # Handle objects with attributes by converting to dict first
        return make_json_serializable(obj.__dict__)
    else:
        # Last resort: convert to string
        return str(obj)

async def validate_plaid_token(access_token: str) -> bool:
    """
    Validate a Plaid access token by making a lightweight API call
    Returns True if token is valid, False otherwise
    """
    try:
        from plaid.model.accounts_get_request import AccountsGetRequest

        # Make a lightweight accounts request to test token validity
        request = AccountsGetRequest(access_token=access_token)
        response = client.accounts_get(request)

        # If we get here without exception, token is valid
        return True

    except PlaidError as e:
        error_code = getattr(e, 'error_code', 'UNKNOWN')
        logger.warning(f"Token validation failed: {error_code}")
        return False

    except Exception as e:
        logger.error(f"Unexpected error validating token: {str(e)}")
        return False

async def load_user_transactions(firebase_uid: str, db: AsyncSession = None) -> dict:
    """
    Load transaction data for a user from their Plaid connections

    Error Handling & Fallback Scenarios:

    1. User has no Plaid tokens:
       - Returns empty transaction structure: {"added": [], "modified": [], "removed": []}
       - Logs info message
       - Budget system continues to work with default values

    2. Invalid/expired Plaid tokens:
       - Token validation filters out bad tokens before use
       - Continues processing other valid tokens if available
       - Logs warnings for invalid tokens
       - Returns partial data if some tokens work, empty data if none work

    3. Plaid API errors:
       - INVALID_ACCESS_TOKEN/ITEM_LOGIN_REQUIRED: Token needs refresh
       - RATE_LIMIT_EXCEEDED: Rate limiting applied
       - ITEM_NOT_FOUND: Stale token, item was removed
       - Logs specific error codes and continues with other tokens

    4. Network/service errors:
       - Logs full error details with stack trace
       - Returns empty data structure for graceful degradation
       - Budget system remains functional

    5. Database errors:
       - Falls back to creating new database session if none provided
       - Logs errors and returns empty data on failure

    Returns:
        dict: Transaction data in format {"added": [...], "modified": [...], "removed": [...]}
              Always returns valid structure, never None or raises exceptions
    """
    # If no database session provided, we need to get one
    if db is None:
        async for session in get_db():
            return await load_user_transactions(firebase_uid, session)

    try:
        # Get all Plaid tokens for the user
        result = await db.execute(
            select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
        )
        plaid_tokens = result.scalars().all()

        if not plaid_tokens:
            # User has no Plaid connections - return empty data structure
            logger.info(f"User {firebase_uid} has no Plaid tokens, returning empty transaction data")
            return {
                "added": [],
                "modified": [],
                "removed": []
            }

        # Aggregate transactions from all user's Plaid connections
        all_transactions = []
        valid_tokens = 0
        total_filtered_income = 0
        total_filtered_transfers = 0

        for token_obj in plaid_tokens:
            try:
                # Decrypt the access token
                if is_token_encrypted(token_obj.token):
                    access_token = decrypt_plaid_token(token_obj.token)
                else:
                    access_token = token_obj.token

                # Validate token before using it
                if not await validate_plaid_token(access_token):
                    logger.warning(f"Skipping invalid token for user {firebase_uid}")
                    continue

                valid_tokens += 1

                # Fetch transactions for the current month and previous 2 months
                # This ensures we have complete calendar months for proper comparison
                now = datetime.now()
                current_month_start = datetime(now.year, now.month, 1).date()

                # Go back 2 months to ensure we have previous month data for comparison
                if now.month >= 3:
                    start_month = now.month - 2
                    start_year = now.year
                elif now.month == 2:
                    start_month = 12
                    start_year = now.year - 1
                else:  # now.month == 1
                    start_month = 11
                    start_year = now.year - 1

                start_date = datetime(start_year, start_month, 1).date()
                end_date = now.date()

                request = TransactionsGetRequest(
                    access_token=access_token,
                    start_date=start_date,
                    end_date=end_date,
                    options=TransactionsGetRequestOptions(count=500, offset=0)
                )

                response = client.transactions_get(request)
                transactions = response['transactions']

                # Convert Plaid response to our expected format with aggressive JSON serialization
                for transaction in transactions:
                    # First convert to dict
                    transaction_dict = transaction.to_dict()

                    # Filter out income transactions (negative amounts in Plaid)
                    # Plaid uses positive amounts for debits (spending) and negative for credits (income/refunds)
                    if transaction_dict.get('amount', 0) < 0:
                        total_filtered_income += 1
                        logger.debug(f"Filtering out income transaction: {transaction_dict.get('merchant_name', 'Unknown')} amount: {transaction_dict.get('amount')}")
                        continue

                    # Filter out transfer transactions to avoid double-counting spending
                    # These represent money movement, not actual purchases
                    pfc = transaction_dict.get('personal_finance_category', {})
                    primary_category = pfc.get('primary', '')
                    detailed_category = pfc.get('detailed', '')

                    is_transfer = (
                        primary_category == 'TRANSFER_OUT' or  # All outbound transfers
                        detailed_category == 'LOAN_PAYMENTS_CREDIT_CARD_PAYMENT'  # Credit card payments specifically
                    )

                    if is_transfer:
                        total_filtered_transfers += 1
                        merchant_name = transaction_dict.get('merchant_name', 'Unknown')
                        amount = transaction_dict.get('amount', 0)
                        logger.debug(f"Filtering out transfer transaction: {merchant_name} amount: ${amount:.2f} category: {primary_category}/{detailed_category}")
                        continue

                    # Then do a JSON round-trip to force all objects to be serializable
                    # This will catch any deeply nested date objects that to_dict() missed
                    try:
                        # Use the custom serializer to handle dates properly
                        json_str = json.dumps(transaction_dict, default=lambda obj: obj.isoformat() if hasattr(obj, 'isoformat') else str(obj))
                        serializable_transaction = json.loads(json_str)
                        all_transactions.append(serializable_transaction)
                    except Exception as e:
                        logger.error(f"Failed to serialize transaction: {str(e)}")
                        # Skip this transaction rather than failing entirely
                        continue

            except PlaidError as plaid_error:
                # Handle specific Plaid API errors
                error_code = getattr(plaid_error, 'error_code', 'UNKNOWN')
                error_message = getattr(plaid_error, 'error_message', str(plaid_error))

                logger.warning(f"Plaid API error for user {firebase_uid}: {error_code} - {error_message}")

                # Handle specific error cases
                if error_code in ['INVALID_ACCESS_TOKEN', 'ITEM_LOGIN_REQUIRED']:
                    logger.info(f"Token may be expired/invalid for user {firebase_uid}: {error_code}")
                    # TODO: Could implement token refresh logic here
                elif error_code == 'RATE_LIMIT_EXCEEDED':
                    logger.warning(f"Rate limit exceeded for user {firebase_uid}, skipping this token")
                elif error_code == 'ITEM_NOT_FOUND':
                    logger.warning(f"Plaid item not found for user {firebase_uid}, token may be stale")

                # Continue with other tokens regardless of specific error
                continue

            except Exception as token_error:
                # Handle any other unexpected errors
                logger.error(f"Unexpected error fetching transactions for user {firebase_uid}: {str(token_error)}")
                continue

        # Create transaction data in expected format (NOT serialized yet for frivolous classifier)
        transaction_data = {
            "transactions": all_transactions,
            "added": all_transactions,
            "modified": [],
            "removed": []
        }

        # Apply frivolous classification BEFORE serialization
        classified_data = fc.classify(transaction_data)

        logger.info(f"Successfully loaded {len(all_transactions)} spending transactions for user {firebase_uid} from {valid_tokens}/{len(plaid_tokens)} valid Plaid connections (filtered out {total_filtered_income} income transactions and {total_filtered_transfers} transfer transactions)")

        # Transactions are already fully serialized from the JSON round-trip above
        final_data = {
            "added": classified_data.get("added", []),
            "modified": classified_data.get("modified", []),
            "removed": classified_data.get("removed", [])
        }

        # No need for additional serialization since transactions are already serialized
        return final_data

    except Exception as e:
        # Log the error and return empty data rather than failing completely
        logger.error(f"Error loading user transactions for {firebase_uid}: {str(e)}", exc_info=True)

        # Return empty data structure so budget system can still function
        return {
            "added": [],
            "modified": [],
            "removed": []
        }

async def calculate_average_monthly_income(firebase_uid: str, db: AsyncSession = None) -> float:
    """
    Calculate average monthly income from the last 3 months of transactions

    Args:
        firebase_uid: User's Firebase UID
        db: Database session

    Returns:
        float: Average monthly income amount, or 4000.0 as fallback
    """
    # If no database session provided, get one
    if db is None:
        async for session in get_db():
            return await calculate_average_monthly_income(firebase_uid, session)

    try:
        # Get all Plaid tokens for the user
        result = await db.execute(
            select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
        )
        plaid_tokens = result.scalars().all()

        if not plaid_tokens:
            logger.info(f"User {firebase_uid} has no Plaid tokens, returning default income")
            return 4000.0

        # Collect income transactions from all accounts
        all_income_transactions = []
        valid_tokens = 0

        for token_obj in plaid_tokens:
            try:
                # Decrypt the access token
                if is_token_encrypted(token_obj.token):
                    access_token = decrypt_plaid_token(token_obj.token)
                else:
                    access_token = token_obj.token

                # Validate token before using it
                if not await validate_plaid_token(access_token):
                    logger.warning(f"Skipping invalid token for user {firebase_uid}")
                    continue

                valid_tokens += 1

                # Fetch transactions for current month and previous 2 months for consistent income calculation
                now = datetime.now()

                # Go back 2 months to match the spending transaction logic
                if now.month >= 3:
                    start_month = now.month - 2
                    start_year = now.year
                elif now.month == 2:
                    start_month = 12
                    start_year = now.year - 1
                else:  # now.month == 1
                    start_month = 11
                    start_year = now.year - 1

                start_date = datetime(start_year, start_month, 1).date()
                end_date = now.date()

                request = TransactionsGetRequest(
                    access_token=access_token,
                    start_date=start_date,
                    end_date=end_date,
                    options=TransactionsGetRequestOptions(count=200, offset=0)  # Reduced count for performance
                )

                response = client.transactions_get(request)
                transactions = response['transactions']

                # Filter for income transactions only (negative amounts)
                for transaction in transactions:
                    transaction_dict = transaction.to_dict()
                    amount = transaction_dict.get('amount', 0)

                    # Income transactions are negative in Plaid
                    if amount < 0:
                        pfc = transaction_dict.get('personal_finance_category')
                        merchant_name = transaction_dict.get('merchant_name', 'Unknown')
                        account = transaction_dict.get('account_id', 'Unknown')

                        # Accept income transactions with multiple criteria:
                        # 1. Explicitly marked as INCOME category
                        # 2. Large negative amounts (likely payroll) - over $300
                        # 3. Common payroll keywords in merchant name
                        is_income = False
                        income_category = 'INCOME_OTHER'

                        if pfc and pfc.get('primary') == 'INCOME':
                            is_income = True
                            income_category = pfc.get('detailed', 'INCOME_OTHER')
                        elif abs(amount) >= 300:  # Large deposits likely to be income (lowered threshold)
                            is_income = True
                        elif any(keyword in merchant_name.upper() for keyword in [
                            'PAYROLL', 'SALARY', 'DIRECT DEP', 'DEPOSIT', 'PAY', 'WAGES',
                            'EMPLOYER', 'COMPANY', 'INC', 'LLC', 'CORP', 'TRANSFER'
                        ]):
                            is_income = True
                        # Accept any negative transaction over $100 from checking accounts (be more permissive)
                        elif abs(amount) >= 100:
                            is_income = True

                        # Log accepted transactions only
                        if is_income:
                            logger.info(f"INCOME FOUND: {merchant_name}, ${abs(amount):.2f}, {transaction_dict.get('date')}")

                        if is_income:
                            all_income_transactions.append({
                                'amount': abs(amount),  # Convert to positive
                                'date': transaction_dict.get('date'),
                                'merchant_name': merchant_name,
                                'category': income_category
                            })

            except PlaidError as plaid_error:
                error_code = getattr(plaid_error, 'error_code', 'UNKNOWN')
                logger.warning(f"Plaid API error for income calculation {firebase_uid}: {error_code}")
                continue

            except Exception as token_error:
                logger.error(f"Error fetching income transactions for {firebase_uid}: {str(token_error)}")
                continue

        # Calculate average monthly income
        if not all_income_transactions:
            logger.info(f"No income transactions found for user {firebase_uid}, using default $4000")
            return 4000.0

        logger.info(f"Found {len(all_income_transactions)} total income transactions for user {firebase_uid}")

        # Group transactions by month and calculate monthly totals
        monthly_income = {}
        for transaction in all_income_transactions:
            try:
                # Handle both string and datetime.date objects
                trans_date_raw = transaction['date']
                if isinstance(trans_date_raw, str):
                    trans_date = datetime.strptime(trans_date_raw, '%Y-%m-%d')
                elif hasattr(trans_date_raw, 'year') and hasattr(trans_date_raw, 'month'):
                    # Already a date/datetime object
                    trans_date = trans_date_raw
                else:
                    logger.warning(f"Unknown date format: {trans_date_raw} ({type(trans_date_raw)})")
                    continue

                month_key = f"{trans_date.year}-{trans_date.month:02d}"

                if month_key not in monthly_income:
                    monthly_income[month_key] = 0.0

                monthly_income[month_key] += transaction['amount']

            except (ValueError, KeyError, AttributeError) as date_error:
                logger.warning(f"Error processing date in income transaction: {transaction} - {date_error}")
                continue

        if not monthly_income:
            logger.info(f"No valid monthly income data for user {firebase_uid}")
            return 4000.0

        # Calculate average across available months
        total_income = sum(monthly_income.values())
        num_months = len(monthly_income)
        average_monthly_income = total_income / num_months

        logger.info(f"Calculated average monthly income for user {firebase_uid}: ${average_monthly_income:.2f} over {num_months} months (total: ${total_income:.2f})")

        # Return average, with minimum threshold of 1000 and maximum reasonable threshold of 50000
        return max(1000.0, min(50000.0, round(average_monthly_income, 2)))

    except Exception as e:
        logger.error(f"Error calculating average income for {firebase_uid}: {str(e)}", exc_info=True)
        return 4000.0  # Fallback default