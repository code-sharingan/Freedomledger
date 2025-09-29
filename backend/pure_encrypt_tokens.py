#!/usr/bin/env python3
"""
Pure Python script to encrypt tokens - NO SQLAlchemy imports at all.
Only uses psycopg2 and the encryption functions.
"""

import os
import sys
import base64
import psycopg2
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend

# Load environment variables manually (avoiding dotenv conflicts)
def load_env_file():
    """Load .env.local manually"""
    env_path = os.path.join(os.path.dirname(__file__), ".env.local")
    env_vars = {}

    if os.path.exists(env_path):
        with open(env_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    env_vars[key.strip()] = value.strip()

    return env_vars

# Pure encryption functions (no imports from other modules)
def encrypt_token(plaintext_token, key_bytes):
    """Encrypt a token using AES-256-GCM"""
    if not plaintext_token:
        raise ValueError("Token cannot be empty")

    # Generate a random 96-bit IV for GCM
    iv = os.urandom(12)

    # Create cipher
    cipher = Cipher(
        algorithms.AES(key_bytes),
        modes.GCM(iv),
        backend=default_backend()
    )
    encryptor = cipher.encryptor()

    # Encrypt the token
    ciphertext = encryptor.update(plaintext_token.encode()) + encryptor.finalize()

    # Get the authentication tag
    tag = encryptor.tag

    # Combine ciphertext and tag
    encrypted_data = ciphertext + tag

    # Return combined format for single column storage
    iv_b64 = base64.b64encode(iv).decode()
    encrypted_b64 = base64.b64encode(encrypted_data).decode()

    return f"ENCRYPTED:{iv_b64}:{encrypted_b64}"

def is_token_encrypted(token):
    """Check if a token is already encrypted"""
    return token.startswith("ENCRYPTED:")

def get_db_connection(env_vars):
    """Get database connection using psycopg2"""
    database_url = env_vars.get("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL not found in .env.local")

    # Convert async URL to sync
    if "postgresql+asyncpg://" in database_url:
        database_url = database_url.replace("postgresql+asyncpg://", "postgresql://")

    return psycopg2.connect(database_url)

def encrypt_user_tokens(conn, key_bytes):
    """Encrypt User table access tokens"""
    print("🔍 Encrypting User table access tokens...")
    print("-" * 50)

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
                encrypted_token = encrypt_token(access_token, key_bytes)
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

        print(f"\n📊 User tokens: {encrypted_count} encrypted, {already_encrypted} already encrypted")
        return encrypted_count

    finally:
        cursor.close()

def encrypt_plaid_tokens(conn, key_bytes):
    """Encrypt PlaidTokens table"""
    print("\n🔍 Encrypting PlaidTokens table...")
    print("-" * 50)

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
                encrypted_token = encrypt_token(original_token, key_bytes)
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

        print(f"\n📊 Plaid tokens: {encrypted_count} encrypted, {already_encrypted} already encrypted")
        return encrypted_count

    finally:
        cursor.close()

def verify_encryption(conn):
    """Verify encryption status"""
    print("\n🔍 Verifying final encryption state...")
    print("-" * 50)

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
        elif total_encrypted == 0:
            print(f"\n📝 INFO: No tokens found in database")
        else:
            print(f"\n⚠️  WARNING: {total_plain} tokens still in plain text")

        return total_plain == 0

    finally:
        cursor.close()

def main():
    """Main function"""
    print("🔐 PURE TOKEN ENCRYPTION")
    print("=" * 60)
    print("No SQLAlchemy - Pure psycopg2 + cryptography")
    print("=" * 60)

    try:
        # Load environment variables
        env_vars = load_env_file()
        print("✅ Environment loaded")

        # Get encryption key
        encryption_key = env_vars.get("PLAID_TOKEN_ENCRYPTION_KEY")
        if not encryption_key:
            print("❌ ERROR: PLAID_TOKEN_ENCRYPTION_KEY not found in .env.local")
            return

        key_bytes = base64.b64decode(encryption_key.encode())
        print("✅ Encryption key loaded")

        # Connect to database
        conn = get_db_connection(env_vars)
        print("✅ Database connected")

        try:
            # Encrypt tokens
            user_count = encrypt_user_tokens(conn, key_bytes)
            plaid_count = encrypt_plaid_tokens(conn, key_bytes)

            # Commit all changes
            conn.commit()
            print("\n💾 All changes committed to database")

            # Verify results
            success = verify_encryption(conn)

            print("\n" + "=" * 60)
            if success:
                print("🎉 ENCRYPTION COMPLETED SUCCESSFULLY!")
                print(f"Encrypted {user_count + plaid_count} tokens total.")
                print("Database ready for production Plaid tokens!")
            else:
                print("⚠️  PARTIAL SUCCESS - Check results above")

        finally:
            conn.close()

    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        print("\nTroubleshooting:")
        print("1. Check your .env.local file exists")
        print("2. Verify DATABASE_URL and PLAID_TOKEN_ENCRYPTION_KEY are set")
        print("3. Ensure database is accessible")

if __name__ == "__main__":
    main()