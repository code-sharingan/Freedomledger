from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import Optional
from Database import get_db
from Models import User, Client, Advisor
from schemas import ClientReturn
from auth import get_current_user_firebase_uid
from user_helpers import get_user_id_from_firebase_uid

router = APIRouter(prefix="/clients", tags=["clients"])

@router.post("/register")
async def register_client_by_firebase_uid(
    request_data: dict,
    db: AsyncSession = Depends(get_db)
):
    """Register user as client using Firebase UID (for signup flow)"""
    firebase_uid = request_data.get("firebase_uid")
    if not firebase_uid:
        raise HTTPException(status_code=400, detail="firebase_uid is required")
    
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if already a client
    result = await db.execute(
        select(Client).where(Client.client_id == user_id)
    )
    existing_client = result.scalars().first()
    
    if existing_client:
        return {"message": "User is already registered as a client", "client_id": user_id}
    
    # Create client record
    new_client = Client(
        client_id=user_id,
        advisor_id=None  # No advisor assigned initially
    )
    db.add(new_client)
    await db.commit()
    await db.refresh(new_client)
    
    return {"message": "Successfully registered as client", "client_id": user_id}

@router.post("/me/register")
async def register_as_client(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Register current user as a client"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if already a client
    result = await db.execute(
        select(Client).where(Client.client_id == user_id)
    )
    existing_client = result.scalars().first()
    
    if existing_client:
        raise HTTPException(status_code=400, detail="User is already registered as a client")
    
    # Create client record
    new_client = Client(
        client_id=user_id,
        advisor_id=None  # No advisor assigned initially
    )
    db.add(new_client)
    await db.commit()
    await db.refresh(new_client)
    
    return {"message": "Successfully registered as client", "client_id": user_id}

@router.get("/me", response_model=ClientReturn)
async def get_current_client(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get current client info"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if this user is a client
    result = await db.execute(
        select(Client, User)
        .join(User, Client.client_id == User.id)
        .where(Client.client_id == user_id)
    )
    client_data = result.first()
    
    if not client_data:
        raise HTTPException(status_code=404, detail="User is not registered as a client")
    
    client, user = client_data
    return ClientReturn(
        client_id=client.client_id,
        firstname=user.firstname,
        lastname=user.lastname,
        advisor_id=client.advisor_id
    )

@router.get("/me/advisor", response_model=Optional[dict])
async def get_client_advisor(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get current client's advisor info (if assigned)"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Get client info
    client_result = await db.execute(
        select(Client).where(Client.client_id == user_id)
    )
    client = client_result.scalars().first()
    
    if not client:
        raise HTTPException(status_code=404, detail="User is not registered as a client")
    
    if not client.advisor_id:
        return {"message": "No advisor assigned", "advisor": None}
    
    # Get advisor info
    advisor_result = await db.execute(
        select(Advisor, User)
        .join(User, Advisor.advisor_id == User.id)
        .where(Advisor.advisor_id == client.advisor_id)
    )
    advisor_data = advisor_result.first()
    
    if not advisor_data:
        return {"message": "Advisor not found", "advisor": None}
    
    advisor, user = advisor_data
    return {
        "advisor": {
            "advisor_id": advisor.advisor_id,
            "firstname": user.firstname,
            "lastname": user.lastname,
            "email": user.firebase_uid  # Could add email field to user model later
        }
    }

@router.delete("/me/advisor")
async def remove_advisor_assignment(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Remove advisor assignment from current client"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Get client record
    result = await db.execute(
        select(Client).where(Client.client_id == user_id)
    )
    client = result.scalars().first()
    
    if not client:
        raise HTTPException(status_code=404, detail="User is not registered as a client")
    
    if not client.advisor_id:
        raise HTTPException(status_code=400, detail="No advisor currently assigned")
    
    # Remove advisor assignment
    client.advisor_id = None
    await db.commit()
    
    return {"message": "Advisor assignment removed successfully"}