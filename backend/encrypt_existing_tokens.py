#!/usr/bin/env python3
"""
Simple script to encrypt all existing plain text tokens in the database.

This script:
1. Connects to the database synchronously
2. Finds all plain text access tokens
3. Encrypts them using the new system
4. Updates the database
5. Shows progress and final count

No async issues - just straightforward token encryption.
"""

import os
import sys
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

# Add the backend directory to the path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from Models import User, PlaidTokens
from token_encryption import encrypt_plaid_token, is_token_encrypted
from dotenv import load_dotenv

# Load environment variables
load_dotenv(dotenv_path=".env.local", override=True)

def create_sync_engine():
    """Create a synchronous database engine"""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL not found in environment")

    # Convert async URL to sync
    if database_url.startswith("postgresql+asyncpg://"):
        database_url = database_url.replace("postgresql+asyncpg://", "postgresql://")

    return create_engine(database_url)

def encrypt_user_tokens():
    """Encrypt all plain text access tokens in User table"""
    print("🔍 Encrypting User table access tokens...")
    print("-" * 50)

    engine = create_sync_engine()
    Session = sessionmaker(bind=engine)

    with Session() as session:
        # Find all users with access tokens
        users = session.execute(
            select(User).where(
                User.access_token.isnot(None),
                User.access_token != ""
            )
        ).scalars().all()

        if not users:
            print("No users with access tokens found.")
            return 0

        encrypted_count = 0
        already_encrypted = 0

        for user in users:
            print(f"\n👤 User: {user.firebase_uid}")
            print(f"   Processing user token...")

            # Check if already encrypted
            if is_token_encrypted(user.access_token):
                print("   ✅ Already encrypted - skipping")
                already_encrypted += 1
                continue

            try:
                # Encrypt the token
                encrypted_token = encrypt_plaid_token(user.access_token)
                print(f"   🔐 Token encrypted successfully")

                # Update in database
                session.execute(
                    update(User)
                    .where(User.id == user.id)
                    .values(access_token=encrypted_token)
                )

                encrypted_count += 1
                print("   ✅ Updated in database")

            except Exception as e:
                print(f"   ❌ Failed to encrypt: {e}")

        # Commit all changes
        session.commit()
        print(f"\n📊 User tokens: {encrypted_count} encrypted, {already_encrypted} already encrypted")
        return encrypted_count

def encrypt_plaid_tokens():
    """Encrypt all plain text tokens in PlaidTokens table"""
    print("\n🔍 Encrypting PlaidTokens table...")
    print("-" * 50)

    engine = create_sync_engine()
    Session = sessionmaker(bind=engine)

    with Session() as session:
        # Find all plaid tokens
        tokens = session.execute(select(PlaidTokens)).scalars().all()

        if not tokens:
            print("No PlaidTokens found.")
            return 0

        encrypted_count = 0
        already_encrypted = 0

        for token_obj in tokens:
            print(f"\n🔑 Token for user: {token_obj.firebase_uid}")
            print(f"   Processing Plaid token...")

            # Check if already encrypted
            if is_token_encrypted(token_obj.token):
                print("   ✅ Already encrypted - skipping")
                already_encrypted += 1
                continue

            try:
                # Store original token for the WHERE clause
                original_token = token_obj.token

                # Encrypt the token
                encrypted_token = encrypt_plaid_token(original_token)
                print(f"   🔐 Token encrypted successfully")

                # Update in database
                session.execute(
                    update(PlaidTokens)
                    .where(
                        PlaidTokens.firebase_uid == token_obj.firebase_uid,
                        PlaidTokens.token == original_token
                    )
                    .values(token=encrypted_token)
                )

                encrypted_count += 1
                print("   ✅ Updated in database")

            except Exception as e:
                print(f"   ❌ Failed to encrypt: {e}")

        # Commit all changes
        session.commit()
        print(f"\n📊 Plaid tokens: {encrypted_count} encrypted, {already_encrypted} already encrypted")
        return encrypted_count

def verify_encryption():
    """Verify final state of encryption"""
    print("\n🔍 Verifying final encryption state...")
    print("-" * 50)

    engine = create_sync_engine()
    Session = sessionmaker(bind=engine)

    with Session() as session:
        # Check User table
        users = session.execute(
            select(User).where(User.access_token.isnot(None))
        ).scalars().all()

        user_encrypted = sum(1 for user in users if is_token_encrypted(user.access_token))
        user_plain = len(users) - user_encrypted

        # Check PlaidTokens table
        tokens = session.execute(select(PlaidTokens)).scalars().all()

        token_encrypted = sum(1 for token in tokens if is_token_encrypted(token.token))
        token_plain = len(tokens) - token_encrypted

        print(f"👤 User tokens: {user_encrypted} encrypted, {user_plain} plain text")
        print(f"🔑 Plaid tokens: {token_encrypted} encrypted, {token_plain} plain text")

        total_encrypted = user_encrypted + token_encrypted
        total_plain = user_plain + token_plain

        if total_plain == 0:
            print(f"\n🎉 SUCCESS: All {total_encrypted} tokens are now encrypted!")
        else:
            print(f"\n⚠️  WARNING: {total_plain} tokens still in plain text")

        return total_plain == 0

def main():
    """Main function"""
    print("🔐 ENCRYPT EXISTING TOKENS")
    print("=" * 50)
    print("This will encrypt all plain text tokens in your database.")
    print("Existing encrypted tokens will be skipped.")
    print("")

    # Check encryption key
    encryption_key = os.getenv("PLAID_TOKEN_ENCRYPTION_KEY")
    if not encryption_key:
        print("❌ ERROR: PLAID_TOKEN_ENCRYPTION_KEY not found in environment")
        print("Please set your encryption key first.")
        return

    print("✅ Encryption key found")

    try:
        # Encrypt tokens
        user_count = encrypt_user_tokens()
        plaid_count = encrypt_plaid_tokens()

        # Verify results
        success = verify_encryption()

        print("\n" + "=" * 50)
        if success:
            print("🎉 ENCRYPTION COMPLETED SUCCESSFULLY!")
            print(f"Encrypted {user_count + plaid_count} tokens total.")
            print("Your database is now ready for production!")
        else:
            print("⚠️  ENCRYPTION PARTIALLY COMPLETED")
            print("Some tokens may need manual review.")

    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        print("Please check your database connection and encryption key.")

if __name__ == "__main__":
    main()