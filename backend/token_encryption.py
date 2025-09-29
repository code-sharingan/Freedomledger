import os
import base64
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from dotenv import load_dotenv
import secrets

load_dotenv(dotenv_path=".env.local", override=True)

class TokenEncryption:
    def __init__(self):
        self.key = self._get_or_generate_key()

    def _get_or_generate_key(self) -> bytes:
        """Get encryption key from environment or generate a new one"""
        env_key = os.getenv("PLAID_TOKEN_ENCRYPTION_KEY")

        if env_key:
            try:
                return base64.b64decode(env_key.encode())
            except Exception as e:
                raise ValueError(f"Invalid PLAID_TOKEN_ENCRYPTION_KEY format: {e}")
        else:
            raise ValueError(
                "PLAID_TOKEN_ENCRYPTION_KEY not found in environment. "
                "Generate a key using: python -c 'import secrets, base64; print(base64.b64encode(secrets.token_bytes(32)).decode())'"
            )

    def encrypt_token(self, plaintext_token: str) -> str:
        """
        Encrypt a Plaid access token using AES-256-GCM

        Returns a single string in format: "ENCRYPTED:{iv_base64}:{encrypted_data_base64}"
        This allows storage in existing database columns without schema changes.

        Args:
            plaintext_token: The original Plaid access token

        Returns:
            str: Combined encrypted token with IV in format "ENCRYPTED:{iv}:{token}"
        """
        if not plaintext_token:
            raise ValueError("Token cannot be empty")

        # Generate a random 96-bit IV for GCM
        iv = os.urandom(12)

        # Create cipher
        cipher = Cipher(
            algorithms.AES(self.key),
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

    def decrypt_token(self, stored_token: str) -> str:
        """
        Decrypt a Plaid access token using AES-256-GCM

        Handles both new format "ENCRYPTED:{iv}:{token}" and legacy plain text tokens.

        Args:
            stored_token: Either encrypted format or plain text token

        Returns:
            str: The decrypted Plaid access token
        """
        # Check if token is in encrypted format
        if stored_token.startswith("ENCRYPTED:"):
            try:
                # Parse the combined format
                parts = stored_token.split(":", 2)
                if len(parts) != 3:
                    raise ValueError("Invalid encrypted token format")

                _, iv_b64, encrypted_b64 = parts

                # Decode from base64
                encrypted_data = base64.b64decode(encrypted_b64.encode())
                iv_bytes = base64.b64decode(iv_b64.encode())

                # Split ciphertext and authentication tag
                ciphertext = encrypted_data[:-16]  # All but last 16 bytes
                tag = encrypted_data[-16:]         # Last 16 bytes

                # Create cipher
                cipher = Cipher(
                    algorithms.AES(self.key),
                    modes.GCM(iv_bytes, tag),
                    backend=default_backend()
                )
                decryptor = cipher.decryptor()

                # Decrypt and verify
                plaintext = decryptor.update(ciphertext) + decryptor.finalize()

                return plaintext.decode()

            except Exception as e:
                raise ValueError(f"Failed to decrypt token: {e}")
        else:
            # Legacy plain text token - return as-is
            return stored_token

    def is_token_encrypted(self, stored_token: str) -> bool:
        """Check if a token is encrypted or plain text"""
        return stored_token.startswith("ENCRYPTED:")

    @staticmethod
    def generate_encryption_key() -> str:
        """Generate a new base64-encoded 256-bit encryption key"""
        key = secrets.token_bytes(32)  # 256 bits
        return base64.b64encode(key).decode()

# Global instance
token_encryptor = TokenEncryption()

def encrypt_plaid_token(token: str) -> str:
    """Helper function to encrypt a Plaid token"""
    return token_encryptor.encrypt_token(token)

def decrypt_plaid_token(stored_token: str) -> str:
    """Helper function to decrypt a Plaid token"""
    return token_encryptor.decrypt_token(stored_token)

def is_token_encrypted(stored_token: str) -> bool:
    """Helper function to check if a token is encrypted"""
    return token_encryptor.is_token_encrypted(stored_token)