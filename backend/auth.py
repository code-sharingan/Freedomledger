import firebase_admin
from firebase_admin import credentials, auth
from fastapi import HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import os
from dotenv import load_dotenv
import json, base64

load_dotenv(dotenv_path=".env.local", override=True)

# Initialize Firebase Admin SDK
def initialize_firebase():
    """Initialize Firebase Admin SDK with service account credentials"""
    if firebase_admin._apps:
        return

    try:
        # 0) Preferred for EB w/o IAM: full JSON as base64
        b64 = os.getenv("FIREBASE_CONFIG_B64")
        if b64:
            try:
                decoded = base64.b64decode(b64)
                firebase_config = json.loads(decoded)
                # fix escaped newlines in the private key just in case
                if "private_key" in firebase_config:
                    firebase_config["private_key"] = firebase_config["private_key"].replace("\\n", "\n")

                cred = credentials.Certificate(firebase_config)
                firebase_admin.initialize_app(cred)
                print("Firebase Admin SDK initialized from FIREBASE_CONFIG_B64")
                return
            except Exception as e:
                print(f"FIREBASE_CONFIG_B64 decode/parse failed: {type(e).__name__}: {e}")

        # 1) Whole JSON string in FIREBASE_CONFIG (your existing path)
        firebase_config_raw = os.getenv("FIREBASE_CONFIG")
        if firebase_config_raw:
            firebase_config = json.loads(firebase_config_raw)
            if "private_key" in firebase_config:
                firebase_config["private_key"] = firebase_config["private_key"].replace("\\n", "\n")

            cred = credentials.Certificate(firebase_config)
            firebase_admin.initialize_app(cred)
            print("Firebase Admin SDK initialized successfully from FIREBASE_CONFIG")
            return

        # 2) Individual env vars (your existing path)
        if os.getenv("FIREBASE_PRIVATE_KEY"):
            firebase_config = {
                "type": "service_account",
                "project_id": os.getenv("FIREBASE_PROJECT_ID"),
                "private_key_id": os.getenv("FIREBASE_PRIVATE_KEY_ID"),
                "private_key": os.getenv("FIREBASE_PRIVATE_KEY", "").replace("\\n", "\n"),
                "client_email": os.getenv("FIREBASE_CLIENT_EMAIL"),
                "client_id": os.getenv("FIREBASE_CLIENT_ID"),
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
                "client_x509_cert_url": os.getenv("FIREBASE_CLIENT_CERT_URL"),
            }
            cred = credentials.Certificate(firebase_config)
            firebase_admin.initialize_app(cred)
            print("Firebase Admin SDK initialized successfully from individual env vars")
            return

        # 3) Local file fallback (dev)
        local_service_account = os.path.join(os.path.dirname(__file__), 'firebase', 'firebase-service.json')
        if os.path.exists(local_service_account):
            cred = credentials.Certificate(local_service_account)
            firebase_admin.initialize_app(cred)
            print("Firebase Admin SDK initialized successfully with local firebase-service.json")
            return

        # 4) Last resort (ADC)
        firebase_admin.initialize_app()
        print("Firebase Admin SDK initialized with default credentials")

    except Exception as e:
        print(f"Error initializing Firebase Admin SDK: {e}")
        # optional: leave ADC fallback commented out if you prefer failures to be loud

# Initialize Firebase when module is imported
initialize_firebase()

# Security scheme for Bearer token
security = HTTPBearer()

async def verify_firebase_token(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    """
    Verify Firebase ID token and return the decoded token claims
    """
    try:
        # Extract the token
        token = credentials.credentials
        
        # Log token prefix for debugging (don't log full token)
        
        # Verify the ID token with clock skew tolerance
        decoded_token = auth.verify_id_token(token, clock_skew_seconds=60)
        return decoded_token
    except auth.InvalidIdTokenError as e:
        print(f"Invalid token error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except auth.ExpiredIdTokenError as e:
        print(f"Expired token error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except ValueError as e:
        print(f"Value error in token verification: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        print(f"Unexpected error in token verification: {type(e).__name__}: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token verification failed: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )

async def get_current_user_firebase_uid(token_data: dict = Depends(verify_firebase_token)) -> str:
    """
    Extract Firebase UID from verified token
    """
    firebase_uid = token_data.get("uid")
    if not firebase_uid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token: missing user ID"
        )
    return firebase_uid

# Optional: For endpoints that don't require auth but can use it
async def get_optional_user_firebase_uid(credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer(auto_error=False))) -> str | None:
    """
    Optional authentication - returns Firebase UID if token is provided and valid, None otherwise
    """
    if not credentials:
        return None
    
    try:
        decoded_token = auth.verify_id_token(credentials.credentials)
        return decoded_token.get("uid")
    except:
        return None