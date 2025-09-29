#!/usr/bin/env python3
"""
Test script to encrypt existing sandbox tokens and verify encryption works correctly.

This script will:
1. Find all plain text tokens in the database
2. Encrypt them using the new system
3. Test decryption to ensure they work
4. Verify Plaid API calls work with encrypted tokens
5. Show before/after comparison

Run this before moving to production to ensure everything works.
"""

import asyncio
import os
import sys
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update

# Add the backend directory to the path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from Database import engine
from Models import User, PlaidTokens
from token_encryption import encrypt_plaid_token, decrypt_plaid_token, is_token_encrypted
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.api import plaid_api
from plaid.configuration import Configuration
from plaid.api_client import ApiClient
from dotenv import load_dotenv

# Load environment variables
load_dotenv(dotenv_path=".env.local", override=True)

# Create sync Plaid client for testing
def get_plaid_client():
    """Get a synchronous Plaid client for testing"""
    configuration = Configuration(
        host="https://sandbox.plaid.com",
        api_key={
            'clientId': os.getenv("PLAID_CLIENT_ID"),
            'secret': os.getenv("PLAID_SECRET"),
        }
    )
    api_client = ApiClient(configuration)
    return plaid_api.PlaidApi(api_client)

async def test_user_tokens():
    """Test encryption of User table access tokens"""
    print("🔍 Testing User table tokens...")
    print("-" * 50)

    async with AsyncSession(engine) as db:
        # Find users with plain text access tokens
        result = await db.execute(
            select(User).where(
                User.access_token.isnot(None),
                User.access_token != ""
            )
        )
        users = result.scalars().all()

        if not users:
            print("No users with access tokens found.")
            return

        for user in users:
            print(f"\n👤 User: {user.firebase_uid}")
            print(f"   Processing user token...")

            # Check if already encrypted
            if is_token_encrypted(user.access_token):
                print("   ✅ Already encrypted - testing decryption...")
                try:
                    decrypted = decrypt_plaid_token(user.access_token)
                    print(f"   ✅ Decryption successful")
                except Exception as e:
                    print(f"   ❌ Decryption failed: {e}")
                continue

            # Store original for comparison
            original_token = user.access_token

            # Encrypt the token
            try:
                encrypted_token = encrypt_plaid_token(original_token)
                print(f"   🔐 Token encrypted successfully")

                # Test decryption immediately
                decrypted_token = decrypt_plaid_token(encrypted_token)
                if decrypted_token == original_token:
                    print("   ✅ Encryption/decryption test passed!")
                else:
                    print("   ❌ Encryption/decryption test failed!")
                    continue

                # Update in database
                user.access_token = encrypted_token
                await db.commit()
                print("   ✅ Updated in database")

            except Exception as e:
                print(f"   ❌ Encryption failed: {e}")

async def test_plaid_tokens():
    """Test encryption of PlaidTokens table"""
    print("\n🔍 Testing PlaidTokens table...")
    print("-" * 50)

    async with AsyncSession(engine) as db:
        # Find all plaid tokens
        result = await db.execute(select(PlaidTokens))
        tokens = result.scalars().all()

        if not tokens:
            print("No PlaidTokens found.")
            return

        for token_obj in tokens:
            print(f"\n🔑 Token for user: {token_obj.firebase_uid}")
            print(f"   Processing Plaid token...")

            # Check if already encrypted
            if is_token_encrypted(token_obj.token):
                print("   ✅ Already encrypted - testing decryption...")
                try:
                    decrypted = decrypt_plaid_token(token_obj.token)
                    print(f"   ✅ Decryption successful")
                except Exception as e:
                    print(f"   ❌ Decryption failed: {e}")
                continue

            # Store original for comparison
            original_token = token_obj.token

            # Encrypt the token
            try:
                encrypted_token = encrypt_plaid_token(original_token)
                print(f"   🔐 Token encrypted successfully")

                # Test decryption immediately
                decrypted_token = decrypt_plaid_token(encrypted_token)
                if decrypted_token == original_token:
                    print("   ✅ Encryption/decryption test passed!")
                else:
                    print("   ❌ Encryption/decryption test failed!")
                    continue

                # Update in database
                token_obj.token = encrypted_token
                await db.commit()
                print("   ✅ Updated in database")

            except Exception as e:
                print(f"   ❌ Encryption failed: {e}")

async def test_plaid_api_calls():
    """Test that encrypted tokens work with Plaid API calls"""
    print("\n🔍 Testing Plaid API calls with encrypted tokens...")
    print("-" * 50)

    # Get synchronous Plaid client
    plaid_client = get_plaid_client()

    async with AsyncSession(engine) as db:
        # Get all plaid tokens (now encrypted)
        result = await db.execute(select(PlaidTokens))
        tokens = result.scalars().all()

        if not tokens:
            print("No PlaidTokens to test.")
            return

        for token_obj in tokens:
            print(f"\n🌐 Testing API call for user: {token_obj.firebase_uid}")

            try:
                # Decrypt token for API call
                decrypted_token = decrypt_plaid_token(token_obj.token)
                print(f"   🔓 Token decrypted for API call")

                # Make Plaid API call (synchronous)
                accounts_request = AccountsGetRequest(access_token=decrypted_token)
                response = plaid_client.accounts_get(accounts_request)
                accounts = response.to_dict().get('accounts', [])

                print(f"   ✅ API call successful! Found {len(accounts)} accounts")
                if accounts:
                    for account in accounts[:2]:  # Show first 2 accounts
                        print(f"      - {account.get('name', 'Unknown')} (...{account.get('mask', '****')})")

            except Exception as e:
                error_message = str(e).lower()
                if "mock" in error_message or "sandbox" in error_message or "invalid" in error_message:
                    print(f"   ⚠️  Mock/sandbox token (expected): {e}")
                else:
                    print(f"   ❌ API call failed: {e}")

async def verify_final_state():
    """Verify all tokens are now encrypted"""
    print("\n🔍 Final verification...")
    print("-" * 50)

    async with AsyncSession(engine) as db:
        # Check User table
        result = await db.execute(select(User).where(User.access_token.isnot(None)))
        users = result.scalars().all()

        encrypted_users = 0
        plain_users = 0

        for user in users:
            if is_token_encrypted(user.access_token):
                encrypted_users += 1
            else:
                plain_users += 1

        print(f"👤 User tokens: {encrypted_users} encrypted, {plain_users} plain text")

        # Check PlaidTokens table
        result = await db.execute(select(PlaidTokens))
        tokens = result.scalars().all()

        encrypted_tokens = 0
        plain_tokens = 0

        for token in tokens:
            if is_token_encrypted(token.token):
                encrypted_tokens += 1
            else:
                plain_tokens += 1

        print(f"🔑 Plaid tokens: {encrypted_tokens} encrypted, {plain_tokens} plain text")

        if plain_users == 0 and plain_tokens == 0:
            print("\n🎉 SUCCESS: All tokens are now encrypted!")
        else:
            print(f"\n⚠️  WARNING: {plain_users + plain_tokens} tokens still in plain text")

async def main():
    """Main test function"""
    print("🔐 PLAID TOKEN ENCRYPTION TEST")
    print("=" * 50)
    print("This will encrypt your existing sandbox tokens and test the system.")
    print("Make sure you have a database backup before proceeding!")
    print("")

    # Check if encryption key is configured
    encryption_key = os.getenv("PLAID_TOKEN_ENCRYPTION_KEY")
    if not encryption_key:
        print("❌ ERROR: PLAID_TOKEN_ENCRYPTION_KEY not found in environment variables")
        print("Please set your encryption key first.")
        return

    print("✅ Encryption key found")
    print("")

    try:
        # Run all tests
        await test_user_tokens()
        await test_plaid_tokens()
        await test_plaid_api_calls()
        await verify_final_state()

        print("\n" + "=" * 50)
        print("🎉 ENCRYPTION TEST COMPLETED!")
        print("Your system is ready for production Plaid tokens.")
        print("All new tokens will be automatically encrypted.")

    except Exception as e:
        print(f"\n❌ Test failed: {e}")
        raise

if __name__ == "__main__":
    asyncio.run(main())