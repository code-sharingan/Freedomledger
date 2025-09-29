#!/usr/bin/env python3
"""
Ultra-simple script to encrypt tokens using raw SQL.
Avoids all SQLAlchemy async/sync conflicts.
"""

import os
import sys
import psycopg2
from dotenv import load_dotenv

# Add the backend directory to the path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from token_encryption import encrypt_plaid_token, is_token_encrypted

# Load environment variables
load_dotenv(dotenv_path=".env.local", override=True)

def get_db_connection():
    """Get a simple psycopg2 connection"""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL not found in environment")

    # Convert async URL to sync if needed
    if "postgresql+asyncpg://" in database_url:
        database_url = database_url.replace("postgresql+asyncpg://", "postgresql://")

    return psycopg2.connect(database_url)

def encrypt_user_tokens():
    """Encrypt User table access tokens using raw SQL"""
    print("🔍 Encrypting User table access tokens...")
    print("-" * 50)

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Get all users with access tokens
        cursor.execute("""
            SELECT id, firebase_uid, access_token
            FROM users
            WHERE access_token IS NOT NULL AND access_token != ''
        """)

        users = cursor.fetchall()

        if not users:
            print("No users with access tokens found.")
            return 0

        encrypted_count = 0
        already_encrypted = 0

        for user_id, firebase_uid, access_token in users:
            print(f"\n👤 User: {firebase_uid}")
            print(f"   Processing user token...")

            # Check if already encrypted
            if is_token_encrypted(access_token):
                print("   ✅ Already encrypted - skipping")
                already_encrypted += 1
                continue

            try:
                # Encrypt the token
                encrypted_token = encrypt_plaid_token(access_token)
                print(f"   🔐 Token encrypted successfully")

                # Update in database
                cursor.execute("""
                    UPDATE users
                    SET access_token = %s
                    WHERE id = %s
                """, (encrypted_token, user_id))

                encrypted_count += 1
                print("   ✅ Updated in database")

            except Exception as e:
                print(f"   ❌ Failed to encrypt: {e}")

        conn.commit()
        print(f"\n📊 User tokens: {encrypted_count} encrypted, {already_encrypted} already encrypted")
        return encrypted_count

    finally:
        cursor.close()
        conn.close()

def encrypt_plaid_tokens():
    """Encrypt PlaidTokens table using raw SQL"""
    print("\n🔍 Encrypting PlaidTokens table...")
    print("-" * 50)

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Get all plaid tokens
        cursor.execute("SELECT firebase_uid, token FROM plaidtokens")
        tokens = cursor.fetchall()

        if not tokens:
            print("No PlaidTokens found.")
            return 0

        encrypted_count = 0
        already_encrypted = 0

        for firebase_uid, token in tokens:
            print(f"\n🔑 Token for user: {firebase_uid}")
            print(f"   Processing Plaid token...")

            # Check if already encrypted
            if is_token_encrypted(token):
                print("   ✅ Already encrypted - skipping")
                already_encrypted += 1
                continue

            try:
                # Store original for WHERE clause
                original_token = token

                # Encrypt the token
                encrypted_token = encrypt_plaid_token(original_token)
                print(f"   🔐 Token encrypted successfully")

                # Update in database
                cursor.execute("""
                    UPDATE plaidtokens
                    SET token = %s
                    WHERE firebase_uid = %s AND token = %s
                """, (encrypted_token, firebase_uid, original_token))

                encrypted_count += 1
                print("   ✅ Updated in database")

            except Exception as e:
                print(f"   ❌ Failed to encrypt: {e}")

        conn.commit()
        print(f"\n📊 Plaid tokens: {encrypted_count} encrypted, {already_encrypted} already encrypted")
        return encrypted_count

    finally:
        cursor.close()
        conn.close()

def verify_encryption():
    """Verify encryption using raw SQL"""
    print("\n🔍 Verifying final encryption state...")
    print("-" * 50)

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Check User table
        cursor.execute("SELECT access_token FROM users WHERE access_token IS NOT NULL")
        user_tokens = cursor.fetchall()

        user_encrypted = sum(1 for (token,) in user_tokens if is_token_encrypted(token))
        user_plain = len(user_tokens) - user_encrypted

        # Check PlaidTokens table
        cursor.execute("SELECT token FROM plaidtokens")
        plaid_tokens = cursor.fetchall()

        plaid_encrypted = sum(1 for (token,) in plaid_tokens if is_token_encrypted(token))
        plaid_plain = len(plaid_tokens) - plaid_encrypted

        print(f"👤 User tokens: {user_encrypted} encrypted, {user_plain} plain text")
        print(f"🔑 Plaid tokens: {plaid_encrypted} encrypted, {plaid_plain} plain text")

        total_encrypted = user_encrypted + plaid_encrypted
        total_plain = user_plain + plaid_plain

        if total_plain == 0 and total_encrypted > 0:
            print(f"\n🎉 SUCCESS: All {total_encrypted} tokens are now encrypted!")
        elif total_plain == 0 and total_encrypted == 0:
            print(f"\n📝 INFO: No tokens found in database")
        else:
            print(f"\n⚠️  WARNING: {total_plain} tokens still in plain text")

        return total_plain == 0

    finally:
        cursor.close()
        conn.close()

def main():
    """Main function"""
    print("🔐 SIMPLE TOKEN ENCRYPTION")
    print("=" * 50)
    print("This will encrypt all plain text tokens using raw SQL.")
    print("No SQLAlchemy - no async conflicts!")
    print("")

    # Check encryption key
    encryption_key = os.getenv("PLAID_TOKEN_ENCRYPTION_KEY")
    if not encryption_key:
        print("❌ ERROR: PLAID_TOKEN_ENCRYPTION_KEY not found")
        return

    print("✅ Encryption key found")

    try:
        # Test database connection
        conn = get_db_connection()
        conn.close()
        print("✅ Database connection successful")

        # Encrypt tokens
        user_count = encrypt_user_tokens()
        plaid_count = encrypt_plaid_tokens()

        # Verify results
        success = verify_encryption()

        print("\n" + "=" * 50)
        if success:
            print("🎉 ENCRYPTION COMPLETED!")
            print(f"Processed {user_count + plaid_count} tokens.")
            print("Database ready for production!")
        else:
            print("⚠️  CHECK RESULTS ABOVE")

    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        print("Check your database connection and encryption key.")

if __name__ == "__main__":
    main()