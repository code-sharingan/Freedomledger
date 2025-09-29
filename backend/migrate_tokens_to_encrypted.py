#!/usr/bin/env python3
"""
Production-ready script to encrypt existing Plaid access tokens in the database.

This script:
1. Uses reliable psycopg2 connections (no async issues)
2. Works within database transactions (safe rollback)
3. Handles Windows encoding issues (no Unicode emojis)
4. Validates encryption before committing
5. Provides detailed logging and error handling

Safe for production use - uses transactions so changes can be rolled back if issues occur.
"""

import os
import sys
import psycopg2
import logging
from typing import Tuple, List
from dotenv import load_dotenv

# Add the backend directory to the path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from token_encryption import encrypt_plaid_token, decrypt_plaid_token, is_token_encrypted

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('token_migration.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

def load_environment() -> bool:
    """Load and validate environment variables"""
    # Try to load from the backend directory first
    backend_env = os.path.join(os.path.dirname(__file__), '.env.local')
    root_env = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'freedomledger', '.env.local')

    if os.path.exists(backend_env):
        load_dotenv(dotenv_path=backend_env, override=True)
        logger.info(f"Loaded environment from: {backend_env}")
    elif os.path.exists(root_env):
        load_dotenv(dotenv_path=root_env, override=True)
        logger.info(f"Loaded environment from: {root_env}")
    else:
        logger.error("No .env.local file found in backend/ or freedomledger/ directories")
        return False

    # Validate required environment variables
    encryption_key = os.getenv("PLAID_TOKEN_ENCRYPTION_KEY")
    database_url = os.getenv("DATABASE_URL")

    if not encryption_key:
        logger.error("PLAID_TOKEN_ENCRYPTION_KEY not found in environment")
        logger.info("Generate a key with: python -c \"import secrets, base64; print(base64.b64encode(secrets.token_bytes(32)).decode())\"")
        return False

    if not database_url:
        logger.error("DATABASE_URL not found in environment")
        return False

    logger.info("Environment variables validated successfully")
    return True

def get_database_connection():
    """Get a reliable database connection"""
    database_url = os.getenv("DATABASE_URL")

    # Convert async URL to sync if needed
    if "postgresql+asyncpg://" in database_url:
        database_url = database_url.replace("postgresql+asyncpg://", "postgresql://")

    try:
        conn = psycopg2.connect(database_url)
        conn.autocommit = False  # Use explicit transactions
        logger.info("Database connection established")
        return conn
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
        raise

def validate_encryption(original_token: str, encrypted_token: str) -> bool:
    """Validate that encryption/decryption works correctly"""
    try:
        if not is_token_encrypted(encrypted_token):
            logger.error("Token is not in encrypted format")
            return False

        decrypted_token = decrypt_plaid_token(encrypted_token)
        if decrypted_token != original_token:
            logger.error("Decrypted token does not match original")
            return False

        return True
    except Exception as e:
        logger.error(f"Encryption validation failed: {e}")
        return False

def migrate_user_tokens(cursor) -> Tuple[int, int]:
    """Migrate access tokens in the users table"""
    logger.info("Starting migration of User table access tokens...")

    # Get all users with access tokens
    cursor.execute("""
        SELECT id, firebase_uid, access_token
        FROM users
        WHERE access_token IS NOT NULL AND access_token != ''
    """)

    users = cursor.fetchall()

    if not users:
        logger.info("No users with access tokens found")
        return 0, 0

    encrypted_count = 0
    already_encrypted_count = 0

    for user_id, firebase_uid, access_token in users:
        logger.info(f"Processing user: {firebase_uid}")

        # Check if already encrypted
        if is_token_encrypted(access_token):
            logger.info(f"  Token already encrypted - skipping")
            already_encrypted_count += 1
            continue

        try:
            # Encrypt the token
            encrypted_token = encrypt_plaid_token(access_token)
            logger.info(f"  Token encrypted successfully")

            # Validate encryption
            if not validate_encryption(access_token, encrypted_token):
                logger.error(f"  Encryption validation failed - skipping user")
                continue

            # Update in database
            cursor.execute("""
                UPDATE users
                SET access_token = %s
                WHERE id = %s
            """, (encrypted_token, user_id))

            encrypted_count += 1
            logger.info(f"  Database updated successfully")

        except Exception as e:
            logger.error(f"  Failed to encrypt token: {e}")
            continue

    logger.info(f"User tokens: {encrypted_count} encrypted, {already_encrypted_count} already encrypted")
    return encrypted_count, already_encrypted_count

def migrate_plaid_tokens(cursor) -> Tuple[int, int]:
    """Migrate tokens in the plaidtokens table"""
    logger.info("Starting migration of PlaidTokens table...")

    # Get all plaid tokens
    cursor.execute("SELECT firebase_uid, token FROM plaidtokens")
    tokens = cursor.fetchall()

    if not tokens:
        logger.info("No Plaid tokens found")
        return 0, 0

    encrypted_count = 0
    already_encrypted_count = 0

    for firebase_uid, token in tokens:
        logger.info(f"Processing token for user: {firebase_uid}")

        # Check if already encrypted
        if is_token_encrypted(token):
            logger.info(f"  Token already encrypted - skipping")
            already_encrypted_count += 1
            continue

        try:
            # Store original for WHERE clause
            original_token = token

            # Encrypt the token
            encrypted_token = encrypt_plaid_token(original_token)
            logger.info(f"  Token encrypted successfully")

            # Validate encryption
            if not validate_encryption(original_token, encrypted_token):
                logger.error(f"  Encryption validation failed - skipping token")
                continue

            # Update in database using original token in WHERE clause
            cursor.execute("""
                UPDATE plaidtokens
                SET token = %s
                WHERE firebase_uid = %s AND token = %s
            """, (encrypted_token, firebase_uid, original_token))

            if cursor.rowcount != 1:
                logger.error(f"  Expected to update 1 row, but updated {cursor.rowcount} rows")
                continue

            encrypted_count += 1
            logger.info(f"  Database updated successfully")

        except Exception as e:
            logger.error(f"  Failed to encrypt token: {e}")
            continue

    logger.info(f"Plaid tokens: {encrypted_count} encrypted, {already_encrypted_count} already encrypted")
    return encrypted_count, already_encrypted_count

def verify_final_state(cursor) -> bool:
    """Verify that all tokens are now encrypted"""
    logger.info("Verifying final encryption state...")

    # Check User table
    cursor.execute("SELECT access_token FROM users WHERE access_token IS NOT NULL AND access_token != ''")
    user_tokens = cursor.fetchall()

    user_encrypted = sum(1 for (token,) in user_tokens if is_token_encrypted(token))
    user_plain = len(user_tokens) - user_encrypted

    # Check PlaidTokens table
    cursor.execute("SELECT token FROM plaidtokens")
    plaid_tokens = cursor.fetchall()

    plaid_encrypted = sum(1 for (token,) in plaid_tokens if is_token_encrypted(token))
    plaid_plain = len(plaid_tokens) - plaid_encrypted

    logger.info(f"Final state - User tokens: {user_encrypted} encrypted, {user_plain} plain text")
    logger.info(f"Final state - Plaid tokens: {plaid_encrypted} encrypted, {plaid_plain} plain text")

    total_encrypted = user_encrypted + plaid_encrypted
    total_plain = user_plain + plaid_plain

    if total_plain == 0 and total_encrypted > 0:
        logger.info(f"SUCCESS: All {total_encrypted} tokens are now encrypted!")
        return True
    elif total_encrypted == 0:
        logger.info("INFO: No tokens found in database")
        return True
    else:
        logger.warning(f"WARNING: {total_plain} tokens still in plain text")
        return False

def main():
    """Main migration function"""
    print("PLAID TOKEN ENCRYPTION MIGRATION")
    print("=" * 50)
    print("This script will encrypt all plain text Plaid tokens in the database.")
    print("Changes are made within a transaction and can be rolled back if issues occur.")
    print()

    # Load and validate environment
    if not load_environment():
        sys.exit(1)

    # Get database connection
    try:
        conn = get_database_connection()
    except Exception as e:
        logger.error(f"Could not connect to database: {e}")
        sys.exit(1)

    try:
        cursor = conn.cursor()

        logger.info("Starting token encryption migration...")

        # Migrate tokens (within transaction)
        user_encrypted, user_already_encrypted = migrate_user_tokens(cursor)
        plaid_encrypted, plaid_already_encrypted = migrate_plaid_tokens(cursor)

        # Verify final state before committing
        verification_passed = verify_final_state(cursor)

        if verification_passed:
            # Commit the transaction
            conn.commit()
            logger.info("Transaction committed successfully!")

            total_processed = user_encrypted + plaid_encrypted
            total_already_encrypted = user_already_encrypted + plaid_already_encrypted

            print()
            print("=" * 50)
            print("MIGRATION COMPLETED SUCCESSFULLY!")
            print(f"Encrypted {total_processed} tokens")
            print(f"Found {total_already_encrypted} already encrypted tokens")
            print("Database is ready for production with encrypted tokens!")
            print("=" * 50)

        else:
            # Rollback the transaction
            conn.rollback()
            logger.error("Verification failed - transaction rolled back")
            print()
            print("=" * 50)
            print("MIGRATION FAILED - NO CHANGES MADE")
            print("Check the logs above for details")
            print("=" * 50)
            sys.exit(1)

    except Exception as e:
        # Rollback on any error
        conn.rollback()
        logger.error(f"Migration failed with error: {e}")
        print()
        print("=" * 50)
        print("MIGRATION FAILED - TRANSACTION ROLLED BACK")
        print(f"Error: {e}")
        print("Check token_migration.log for detailed logs")
        print("=" * 50)
        sys.exit(1)

    finally:
        cursor.close()
        conn.close()
        logger.info("Database connection closed")

if __name__ == "__main__":
    main()