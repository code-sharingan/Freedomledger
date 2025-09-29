from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import HTTPException
from Models import User
import firebase_admin
from firebase_admin import auth
from token_encryption import encrypt_plaid_token

async def get_or_create_user_from_firebase_uid(firebase_uid: str, db: AsyncSession) -> User:
    """
    Get user from Firebase UID, or create if doesn't exist
    """
    # First try to get existing user
    result = await db.execute(select(User).where(User.firebase_uid == firebase_uid))
    user = result.scalars().first()
    
    if user:
        return user
    
    # User doesn't exist, create them
    try:
        # Get user info from Firebase
        firebase_user = auth.get_user(firebase_uid)
        display_name = firebase_user.display_name or ""
        name_parts = display_name.split(" ") if display_name else ["User", ""]
        firstname = name_parts[0] if name_parts else "User"
        lastname = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
        
        # Create new user with encrypted mock Plaid token for now
        mock_token = "mock_access_token_" + firebase_uid[:10]
        encrypted_token = encrypt_plaid_token(mock_token)

        new_user = User(
            firebase_uid=firebase_uid,
            firstname=firstname,
            lastname=lastname,
            access_token=encrypted_token
        )
        
        db.add(new_user)
        await db.commit()
        await db.refresh(new_user)
        
        return new_user
        
    except Exception as e:
        print(f"Error creating user: {e}")
        # If Firebase lookup fails, create with minimal info
        mock_token = "mock_access_token_" + firebase_uid[:10]
        encrypted_token = encrypt_plaid_token(mock_token)

        new_user = User(
            firebase_uid=firebase_uid,
            firstname="User",
            lastname="",
            access_token=encrypted_token
        )
        
        db.add(new_user)
        await db.commit()
        await db.refresh(new_user)
        
        return new_user

async def get_user_id_from_firebase_uid(firebase_uid: str, db: AsyncSession) -> int:
    """
    Get the database user ID from Firebase UID (creates user if doesn't exist)
    """
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    return user.id

async def get_user_from_firebase_uid(firebase_uid: str, db: AsyncSession) -> User:
    """
    Get the full User object from Firebase UID (creates user if doesn't exist)
    """
    return await get_or_create_user_from_firebase_uid(firebase_uid, db) 


async def get_user_only(firebase_uid: str, db:AsyncSession):
    result = await db.execute(select(User).where(User.firebase_uid == firebase_uid))
    user = result.scalars().first()
    
    if user:
        return user
    # if the user does not exist return 0
    return 0