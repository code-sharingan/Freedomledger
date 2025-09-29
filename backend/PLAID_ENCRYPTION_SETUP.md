# Plaid Token Encryption Setup Guide

This guide explains how to set up and use the new Plaid access token encryption system.

## Overview

Plaid access tokens are now encrypted using AES-256-GCM before being stored in the database. This provides security in case of database breaches while maintaining the ability to decrypt tokens for API calls.

**Key Feature**: No database schema changes required! Encryption uses existing columns with a combined format.

## Setup Instructions

### 1. Generate Encryption Key

First, generate a secure 256-bit encryption key:

```bash
python -c "import secrets, base64; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

### 2. Add Key to Environment

Add the generated key to your `.env.local` file:

```env
PLAID_TOKEN_ENCRYPTION_KEY=<your_generated_key_here>
```

### 3. Install Dependencies

Ensure the cryptography library is installed:

```bash
pip install -r requirements.txt
```

### 4. No Database Migration Needed!

The system automatically handles both encrypted and plain text tokens:
- New tokens are automatically encrypted in format: `ENCRYPTED:{iv}:{token}`
- Existing plain text tokens continue to work
- No database schema changes required

## How It Works

### Encryption Process
- New tokens are automatically encrypted using AES-256-GCM
- Each token gets a unique initialization vector (IV)
- Combined format: `ENCRYPTED:{iv_base64}:{encrypted_token_base64}`

### Storage Format
- **Encrypted tokens**: `ENCRYPTED:ABC123...:XYZ789...`
- **Legacy tokens**: Plain text (still supported)
- **Same database columns**: No schema changes needed

### Backward Compatibility
- Automatic detection of encrypted vs plain text tokens
- Legacy tokens continue to work unchanged
- New tokens are automatically encrypted
- Seamless migration without database changes

## Security Benefits

1. **Database Protection**: Tokens are unreadable even with database access
2. **Authenticated Encryption**: AES-GCM provides both confidentiality and integrity
3. **Unique IVs**: Each token has a unique IV preventing pattern attacks
4. **Key Management**: Encryption key stored separately from database

## Verification

Check that encryption is working:

```bash
# Connect to your database and look for encrypted tokens:
# SELECT access_token FROM users WHERE access_token LIKE 'ENCRYPTED:%' LIMIT 5;
# SELECT token FROM plaidtokens WHERE token LIKE 'ENCRYPTED:%' LIMIT 5;
# You should see tokens in format: ENCRYPTED:abc123...:xyz789...
```

## Important Notes

- **Key Security**: Keep the encryption key secure and separate from the database
- **Environment**: The key must be available in all environments (dev, staging, prod)
- **No Migration**: No database migration needed - works with existing schema
- **Gradual Transition**: Old tokens work, new tokens are encrypted automatically

## Files Modified

- `backend/token_encryption.py` - Encryption utilities with combined format
- `backend/routers/users.py` - Updated token handling
- `backend/routers/groups.py` - Updated token handling
- `backend/routers/group_invites.py` - Updated token handling
- `backend/user_helpers.py` - Updated user creation to encrypt mock tokens
- `backend/requirements.txt` - Added cryptography dependency

## Troubleshooting

### Encryption Key Issues
- Ensure encryption key is set in environment
- Key must be valid base64-encoded 32 bytes
- Same key must be used across all environments

### Decryption Errors
- Verify encryption key is correct
- Check token format starts with "ENCRYPTED:"
- Ensure no corruption of stored tokens

### Performance Impact
- Encryption/decryption adds minimal latency (~1ms)
- Legacy plain text tokens have zero overhead
- Consider caching decrypted tokens for high-frequency operations