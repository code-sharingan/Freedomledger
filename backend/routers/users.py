from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete, and_
from Database import get_db
from Models import User , PlaidTokens, UserInvitation, Goals, PreferredBudgetVis, GrpMembers
from schemas import UserCreate, UserReturn, PlaidToken, InvitationCreate, InvitationCreateById, InvitationList, InvitationOut, InvitationUpdate, UserSearchResult
from auth import get_current_user_firebase_uid
from user_helpers import get_or_create_user_from_firebase_uid , get_user_only
from plaid_client import client
from plaid.model.item_remove_request import ItemRemoveRequest
from plaid.model.accounts_get_request import AccountsGetRequest
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from sqlalchemy import or_
import asyncio
from mailer import send_invitation_email
from firebase_admin import auth as firebase_auth
from token_encryption import encrypt_plaid_token, decrypt_plaid_token, is_token_encrypted

class UserProfileUpdate(BaseModel):
    firstname: Optional[str] = None
    lastname: Optional[str] = None

def decrypt_user_access_token(user: User) -> Optional[str]:
    """Helper function to decrypt user's access token, handling both encrypted and plain text tokens"""
    if not user.access_token:
        return None

    try:
        return decrypt_plaid_token(user.access_token)
    except Exception as e:
        print(f"Failed to decrypt user access token: {e}")
        return None

def decrypt_plaid_token_obj(token_obj: PlaidTokens) -> Optional[str]:
    """Helper function to decrypt PlaidTokens object, handling both encrypted and plain text tokens"""
    if not token_obj.token:
        return None

    try:
        return decrypt_plaid_token(token_obj.token)
    except Exception as e:
        print(f"Failed to decrypt plaid token: {e}")
        return None

def get_email_from_firebase_uid(firebase_uid: str) -> Optional[str]:
    """Get email address from Firebase UID"""
    try:
        firebase_user = firebase_auth.get_user(firebase_uid)
        return firebase_user.email
    except Exception:
        return None

router = APIRouter(prefix="/users", tags=["users"])

@router.post("/")
async def create_user(user: UserCreate, db: AsyncSession = Depends(get_db)):
    # Check if firebase_uid already exists
    result = await db.execute(select(User).where(User.firebase_uid == user.firebase_uid))
    existing_user = result.scalars().first()
    
    if existing_user:
        raise HTTPException(status_code=400, detail="User already registered")
    
    # Handle access token encryption if provided
    access_token = user.access_token or ""

    if access_token:
        access_token = encrypt_plaid_token(access_token)

    new_user = User(
        firebase_uid=user.firebase_uid,
        firstname=user.firstname,
        lastname=user.lastname,
        access_token=access_token
    )

    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    
    user_return = UserReturn(
        id=new_user.id,
        firebase_uid=new_user.firebase_uid,
        firstname=new_user.firstname,
        lastname=new_user.lastname
    )
    
    return {"message": "User created successfully", "user": user_return}

@router.get("/me", response_model=UserReturn)
async def get_current_user(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    # This will create the user if they don't exist
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    return UserReturn(
        id=user.id,
        firebase_uid=user.firebase_uid,
        firstname=user.firstname,
        lastname=user.lastname
    )

@router.get("/me/plaid-token", response_model=PlaidToken)
async def get_user_access_token(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    # This will create the user if they don't exist
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)

    # Decrypt the access token before returning
    decrypted_token = decrypt_user_access_token(user)
    return PlaidToken(access_token=decrypted_token or "")

@router.get("/me/accounts")
async def get_user_accounts(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
) -> List[Dict[str, Any]]:
    """Get all connected bank accounts from user's Plaid tokens"""
    try:
        # Get all Plaid tokens for this user
        tokens_result = await db.execute(select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid))
        tokens = tokens_result.scalars().all()
        
        if not tokens:
            return []  # Return empty list if no tokens
        
        # Get accounts from all tokens
        all_formatted_accounts = []
        for token_obj in tokens:
            try:
                # Decrypt token before using with Plaid API
                decrypted_token = decrypt_plaid_token_obj(token_obj)
                if not decrypted_token:
                    print(f"Failed to decrypt token for user {firebase_uid}")
                    continue

                # Get accounts from Plaid
                accounts_request = AccountsGetRequest(access_token=decrypted_token)
                accounts_response = client.accounts_get(accounts_request)
                accounts_data = accounts_response.to_dict()
                
                # Get institution name
                institution_name = accounts_data.get('item', {}).get('institution_id', 'Unknown Bank')
                
                # Format accounts for this token
                for account in accounts_data.get('accounts', []):
                    all_formatted_accounts.append({
                        'account_id': account['account_id'],
                        'account_name': account['name'],
                        'account_type': account['type'],
                        'account_subtype': account.get('subtype', ''),
                        'current_balance': account['balances']['current'],
                        'available_balance': account['balances'].get('available'),
                        'currency': account['balances'].get('iso_currency_code', 'USD'),
                        'plaid_token_id': 'hidden',  # Token reference hidden for security
                        'institution_name': institution_name
                    })
                    
            except Exception as token_error:
                print(f"Error fetching accounts for token (hidden): {str(token_error)}")
                continue  # Skip this token if it fails
        
        return all_formatted_accounts
        
    except Exception as e:
        print(f"Error fetching user accounts: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error fetching accounts: {str(e)}")

@router.get("/me/alltokens")
async def getalltokens(firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)):
    user = await get_user_only(firebase_uid, db)
    if user == 0:
        raise HTTPException(status_code=404, detail="User does not exist")        
    tokens_result = await db.execute(select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid))
    tokens = tokens_result.scalars().all()
    return tokens


@router.delete("/me/plaid-connection")
async def unlink_plaid_connection(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Unlink user's Plaid connection and remove access token"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        
        if not user.access_token:
            raise HTTPException(status_code=400, detail="User has no Plaid connection to remove")
        
        # Remove the item from Plaid
        plaid_removal_status = "success"
        try:
            # Decrypt token before using with Plaid API
            decrypted_token = decrypt_user_access_token(user)
            if not decrypted_token:
                raise HTTPException(status_code=400, detail="Failed to decrypt access token")

            remove_request = ItemRemoveRequest(access_token=decrypted_token)
            client.item_remove(remove_request)
        except Exception as e:
            error_message = str(e).lower()
            if "item not found" in error_message or "invalid access token" in error_message:
                plaid_removal_status = "already_removed"
            else:
                plaid_removal_status = "failed"
            # Continue with removing from database even if Plaid removal fails
        
        # Clear the access token from the user record
        user.access_token = None
        await db.commit()
        
        return {"message": "Plaid connection successfully removed"}
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        print(f"Error unlinking Plaid connection: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error unlinking Plaid connection: {str(e)}")

@router.put("/me/plaid-connection")
async def update_plaid_connection(
    token_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Update user's Plaid access token with a new connection"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        
        # Extract access token from request data
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="access_token is required")
        
        # Encrypt and update the access token in User table (for backward compatibility)
        user.access_token = encrypt_plaid_token(access_token)

        # Also add encrypted token to PlaidTokens table if it doesn't already exist
        encrypted_token = encrypt_plaid_token(access_token)
        existing_token = await db.execute(
            select(PlaidTokens).where(
                PlaidTokens.firebase_uid == firebase_uid,
                PlaidTokens.token == encrypted_token
            )
        )
        if not existing_token.scalars().first():
            new_plaid_token = PlaidTokens(
                firebase_uid=firebase_uid,
                token=encrypted_token
            )
            db.add(new_plaid_token)
        
        await db.commit()
        
        return {"message": "Plaid connection successfully updated", "access_token": access_token}
        
    except Exception as e:
        await db.rollback()
        print(f"Error updating Plaid connection: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error updating Plaid connection: {str(e)}")

@router.post("/me/plaid-tokens")
async def add_plaid_token(
    token_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Add a new Plaid token to the user's account"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        
        # Extract access token from request data
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="access_token is required")
        
        # Encrypt the token before checking/storing
        encrypted_token = encrypt_plaid_token(access_token)

        # Check if this encrypted token already exists
        existing_token = await db.execute(
            select(PlaidTokens).where(
                PlaidTokens.firebase_uid == firebase_uid,
                PlaidTokens.token == encrypted_token
            )
        )
        if existing_token.scalars().first():
            return {"message": "Token already exists", "access_token": access_token}

        # Add new encrypted token to PlaidTokens table
        new_token = PlaidTokens(
            firebase_uid=firebase_uid,
            token=encrypted_token
        )
        db.add(new_token)

        # Also update the User table for backward compatibility (keep the latest token encrypted)
        user.access_token = encrypt_plaid_token(access_token)
        
        await db.commit()
        
        return {"message": "Plaid token successfully added", "access_token": access_token}
        
    except Exception as e:
        await db.rollback()
        print(f"Error adding Plaid token: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error adding Plaid token: {str(e)}")

@router.delete("/me/plaid-tokens")
async def delete_plaid_token(
    token_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Delete a specific Plaid token by token value"""
    try:
        # Extract partial token for identification
        token_reference = token_data.get("token_reference", "")
        if not token_reference:
            raise HTTPException(status_code=400, detail="token_reference is required")
        
        # Find tokens that start with the reference
        tokens_result = await db.execute(
            select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
        )
        all_tokens = tokens_result.scalars().all()
        
        # Find matching token by reference
        token_obj = None
        for token in all_tokens:
            if token.token.startswith(token_reference.replace('...', '')):
                token_obj = token
                break
        
        if not token_obj:
            raise HTTPException(status_code=404, detail="Token not found")
        
        # Remove the item from Plaid
        try:
            # Decrypt token before using with Plaid API
            decrypted_token = decrypt_plaid_token_obj(token_obj)
            if not decrypted_token:
                print(f"Failed to decrypt token for removal (hidden)")
                raise HTTPException(status_code=400, detail="Failed to decrypt token")

            remove_request = ItemRemoveRequest(access_token=decrypted_token)
            client.item_remove(remove_request)
            print("Successfully removed item from Plaid")
        except Exception as e:
            print(f"Warning: Failed to remove item from Plaid: {str(e)}")
            # Continue with database removal even if Plaid removal fails
        
        # Delete from database
        await db.delete(token_obj)
        await db.commit()
        
        return {"message": "Plaid token successfully deleted"}
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        print(f"Error deleting Plaid token: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error deleting Plaid token: {str(e)}")

@router.put("/me/profile", response_model=UserReturn)
async def update_profile(
    profile_data: UserProfileUpdate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Update user's profile information"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        
        # Update fields that were provided
        if profile_data.firstname is not None:
            user.firstname = profile_data.firstname
        if profile_data.lastname is not None:
            user.lastname = profile_data.lastname
        
        await db.commit()
        await db.refresh(user)
        
        return UserReturn(
            id=user.id,
            firebase_uid=user.firebase_uid,
            firstname=user.firstname,
            lastname=user.lastname
        )
        
    except Exception as e:
        await db.rollback()
        print(f"Error updating user profile: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error updating profile: {str(e)}")

# New invitation system endpoints

@router.post("/me/invitations", status_code=201, summary="Send an invitation to a client")
async def send_invitation(
    invitation_data: InvitationCreate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Send an invitation to a client by email"""
    sender = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Find the client by email (assuming email is stored in firebase_uid or we need to search)
    # For now, let's search by email in firebase_uid field
    client_result = await db.execute(
        select(User).where(User.firebase_uid.ilike(f"%{invitation_data.client_email}%"))
    )
    client = client_result.scalars().first()
    
    if not client:
        raise HTTPException(status_code=404, detail="User with this email not found")
    
    if client.id == sender.id:
        raise HTTPException(status_code=400, detail="Cannot send invitation to yourself")
    
    # Check if invitation already exists and is pending
    existing_result = await db.execute(
        select(UserInvitation).where(
            UserInvitation.sender_id == sender.id,
            UserInvitation.client_id == client.id,
            UserInvitation.invitation_type == invitation_data.invitation_type,
            UserInvitation.invitation_status == 'pending'
        )
    )
    if existing_result.scalars().first():
        raise HTTPException(status_code=409, detail="Pending invitation already exists for this user")
    
    # Create new invitation
    new_invitation = UserInvitation(
        sender_id=sender.id,
        client_id=client.id,
        invitation_type=invitation_data.invitation_type,
        invitation_status='pending'
    )
    db.add(new_invitation)
    await db.commit()
    await db.refresh(new_invitation)
    
    # Send email notification asynchronously
    sender_name = f"{sender.firstname} {sender.lastname}" if sender.firstname and sender.lastname else "Your Advisor"
    
    # Get the actual email address from Firebase (for the by-email endpoint, we can use the provided email)
    # But we should also verify it matches what's in Firebase
    client_email = get_email_from_firebase_uid(client.firebase_uid) or invitation_data.client_email
    
    # Run email sending in background to avoid blocking the response
    try:
        email_sent = await asyncio.get_event_loop().run_in_executor(
            None, 
            send_invitation_email, 
            client_email, 
            sender_name, 
            invitation_data.invitation_type
        )
        email_status = "Email notification sent" if email_sent else "Email notification failed"
    except Exception as e:
        email_status = "Email notification failed"
    
    return {
        "message": "Invitation sent successfully",
        "invitation_id": new_invitation.id,
        "client_name": f"{client.firstname} {client.lastname}",
        "email_status": email_status
    }

@router.post("/me/invitations/by-id", status_code=201, summary="Send an invitation to a client by user ID")
async def send_invitation_by_id(
    invitation_data: InvitationCreateById,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Send an invitation to a client by their user ID"""
    sender = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Find the client by ID
    client_result = await db.execute(
        select(User).where(User.id == invitation_data.client_id)
    )
    client = client_result.scalars().first()
    
    if not client:
        raise HTTPException(status_code=404, detail="User not found")
    
    if client.id == sender.id:
        raise HTTPException(status_code=400, detail="Cannot send invitation to yourself")
    
    # Check if invitation already exists and is pending
    existing_result = await db.execute(
        select(UserInvitation).where(
            UserInvitation.sender_id == sender.id,
            UserInvitation.client_id == client.id,
            UserInvitation.invitation_type == invitation_data.invitation_type,
            UserInvitation.invitation_status == 'pending'
        )
    )
    if existing_result.scalars().first():
        raise HTTPException(status_code=409, detail="Pending invitation already exists for this user")
    
    # Create new invitation
    new_invitation = UserInvitation(
        sender_id=sender.id,
        client_id=client.id,
        invitation_type=invitation_data.invitation_type,
        invitation_status='pending'
    )
    db.add(new_invitation)
    await db.commit()
    await db.refresh(new_invitation)
    
    # Send email notification asynchronously
    sender_name = f"{sender.firstname} {sender.lastname}" if sender.firstname and sender.lastname else "Your Advisor"
    
    # Get the actual email address from Firebase
    client_email = get_email_from_firebase_uid(client.firebase_uid)
    
    if not client_email:
        email_status = "Email notification failed: Could not retrieve email address"
    else:
        # Run email sending in background to avoid blocking the response
        try:
            email_sent = await asyncio.get_event_loop().run_in_executor(
                None, 
                send_invitation_email, 
                client_email, 
                sender_name, 
                invitation_data.invitation_type
            )
            email_status = "Email notification sent" if email_sent else "Email notification failed"
        except Exception as e:
            email_status = "Email notification failed"
    
    return {
        "message": "Invitation sent successfully",
        "invitation_id": new_invitation.id,
        "client_name": f"{client.firstname} {client.lastname}",
        "email_status": email_status
    }

@router.get("/me/invitations/received", response_model=InvitationList, summary="Get received invitations")
async def get_received_invitations(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all invitations received by the current user"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Join with sender information
    result = await db.execute(
        select(
            UserInvitation,
            User.firstname.label('sender_firstname'),
            User.lastname.label('sender_lastname')
        ).join(
            User, UserInvitation.sender_id == User.id
        ).where(
            UserInvitation.client_id == user.id,
            UserInvitation.invitation_status == 'pending'
        )
    )
    
    invitations = []
    for invitation, sender_firstname, sender_lastname in result:
        invitations.append(InvitationOut(
            id=invitation.id,
            sender_id=invitation.sender_id,
            client_id=invitation.client_id,
            sender_name=f"{sender_firstname} {sender_lastname}",
            client_name=f"{user.firstname} {user.lastname}",
            invitation_type=invitation.invitation_type,
            invitation_status=invitation.invitation_status,
            created_at=invitation.created_at
        ))
    
    return InvitationList(invitations=invitations)

@router.get("/me/invitations/sent", response_model=InvitationList, summary="Get sent invitations")
async def get_sent_invitations(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all invitations sent by the current user"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Join with client information
    result = await db.execute(
        select(
            UserInvitation,
            User.firstname.label('client_firstname'),
            User.lastname.label('client_lastname')
        ).join(
            User, UserInvitation.client_id == User.id
        ).where(UserInvitation.sender_id == user.id)
    )
    
    invitations = []
    for invitation, client_firstname, client_lastname in result:
        invitations.append(InvitationOut(
            id=invitation.id,
            sender_id=invitation.sender_id,
            client_id=invitation.client_id,
            sender_name=f"{user.firstname} {user.lastname}",
            client_name=f"{client_firstname} {client_lastname}",
            invitation_type=invitation.invitation_type,
            invitation_status=invitation.invitation_status,
            created_at=invitation.created_at
        ))
    
    return InvitationList(invitations=invitations)

@router.put("/me/invitations/{invitation_id}", summary="Respond to an invitation")
async def respond_to_invitation(
    invitation_id: int,
    response: InvitationUpdate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Accept or reject an invitation"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Find the invitation
    result = await db.execute(
        select(UserInvitation).where(
            UserInvitation.id == invitation_id,
            UserInvitation.client_id == user.id,
            UserInvitation.invitation_status == 'pending'
        )
    )
    invitation = result.scalars().first()
    
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found or already responded to")
    
    if response.invitation_status not in ['accepted', 'rejected']:
        raise HTTPException(status_code=400, detail="Status must be 'accepted' or 'rejected'")
    
    # Update invitation status
    invitation.invitation_status = response.invitation_status
    
    # If accepted and it's an advisor_client invitation, create the advisor-client relationship
    if response.invitation_status == 'accepted' and invitation.invitation_type == 'advisor_client':
        from Models import Advisor, Client
        
        # Ensure sender is an advisor
        advisor_result = await db.execute(
            select(Advisor).where(Advisor.advisor_id == invitation.sender_id)
        )
        advisor = advisor_result.scalars().first()
        
        if not advisor:
            # Create advisor record if it doesn't exist
            new_advisor = Advisor(advisor_id=invitation.sender_id)
            db.add(new_advisor)
        
        # Check if client record exists
        client_result = await db.execute(
            select(Client).where(Client.client_id == user.id)
        )
        client = client_result.scalars().first()
        
        if client:
            # Update existing client's advisor
            client.advisor_id = invitation.sender_id
        else:
            # Create new client record
            new_client = Client(client_id=user.id, advisor_id=invitation.sender_id)
            db.add(new_client)
    
    await db.commit()
    
    return {
        "message": f"Invitation {response.invitation_status} successfully",
        "invitation_id": invitation_id,
        "status": response.invitation_status
    }

@router.delete("/me/invitations/{invitation_id}", summary="Cancel a sent invitation")
async def cancel_invitation(
    invitation_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Cancel a sent invitation (only sender can do this)"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Find the invitation
    result = await db.execute(
        select(UserInvitation).where(
            UserInvitation.id == invitation_id,
            UserInvitation.sender_id == user.id,
            UserInvitation.invitation_status == 'pending'
        )
    )
    invitation = result.scalars().first()
    
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found or cannot be cancelled")
    
    await db.delete(invitation)
    await db.commit()
    
    return {"message": "Invitation cancelled successfully"}

@router.get("/search", response_model=List[UserReturn], summary="Search users by name")
async def search_users(
    q: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db),
    limit: int = 10
):
    """Search for users by firstname or lastname"""
    if len(q.strip()) < 2:
        raise HTTPException(status_code=400, detail="Search query must be at least 2 characters")
    
    # Get current user to exclude from search results
    current_user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    search_term = f"%{q.lower()}%"
    
    # Handle full name search (e.g., "John Smith")
    if ' ' in q.strip():
        # Split the search query into parts
        parts = q.lower().split()
        first_part = f"%{parts[0]}%"
        last_part = f"%{parts[-1]}%" if len(parts) > 1 else first_part
        
        result = await db.execute(
            select(User).where(
                or_(
                    # Match firstname and lastname separately
                    User.firstname.ilike(search_term),
                    User.lastname.ilike(search_term),
                    # Match first part in firstname and last part in lastname
                    and_(
                        User.firstname.ilike(first_part),
                        User.lastname.ilike(last_part)
                    ),
                    # Match last part in firstname and first part in lastname (reverse)
                    and_(
                        User.firstname.ilike(last_part),
                        User.lastname.ilike(first_part)
                    )
                ),
                User.id != current_user.id  # Exclude current user from results
            ).limit(limit)
        )
    else:
        # Single word search - search in both firstname and lastname
        result = await db.execute(
            select(User).where(
                or_(
                    User.firstname.ilike(search_term),
                    User.lastname.ilike(search_term)
                ),
                User.id != current_user.id  # Exclude current user from results
            ).limit(limit)
        )
    users = result.scalars().all()
    
    return [
        UserReturn(
            id=user.id,
            firebase_uid=user.firebase_uid,
            firstname=user.firstname,
            lastname=user.lastname
        )
        for user in users
    ]

@router.get("/search/email", response_model=UserReturn, summary="Search user by email")
async def search_user_by_email(
    email: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Search for a user by their email (firebase_uid)"""
    if not email.strip():
        raise HTTPException(status_code=400, detail="Email is required")
    
    # Get current user to exclude from search results
    current_user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Search for user by firebase_uid (which should contain email)
    result = await db.execute(
        select(User).where(
            User.firebase_uid.ilike(f"%{email.lower()}%"),
            User.id != current_user.id  # Exclude current user from results
        )
    )
    user = result.scalars().first()
    
    if not user:
        raise HTTPException(status_code=404, detail="User with this email not found")
    
    return UserReturn(
        id=user.id,
        firebase_uid=user.firebase_uid,
        firstname=user.firstname,
        lastname=user.lastname
    )

@router.get("/debug/all", response_model=List[UserReturn], summary="Debug: List all users")
async def debug_list_all_users(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Debug endpoint to see all users in the database"""
    result = await db.execute(select(User))
    users = result.scalars().all()
    
    return [
        UserReturn(
            id=user.id,
            firebase_uid=user.firebase_uid,
            firstname=user.firstname,
            lastname=user.lastname
        )
        for user in users
    ]


@router.delete("/me", summary="Delete user account")
async def delete_user_account(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """
    Delete user account and all associated data.
    This operation cannot be undone.
    """
    try:
        # Get the user record
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        user_id = user.id

        print(f"Starting deletion process for user {user_id} ({firebase_uid})")

        # Track cleanup results for response
        cleanup_results = {
            "plaid_tokens_revoked": 0,
            "plaid_revocation_failures": 0,
            "database_cleanup": "pending"
        }

        # Step 1: External cleanup - Revoke all Plaid tokens
        print("Step 1: Revoking Plaid tokens...")
        tokens_result = await db.execute(
            select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
        )
        plaid_tokens = tokens_result.scalars().all()

        for token_obj in plaid_tokens:
            try:
                # Decrypt token before using with Plaid API
                decrypted_token = decrypt_plaid_token_obj(token_obj)
                if not decrypted_token:
                    print(f"Failed to decrypt token during cleanup (hidden)")
                    cleanup_results["plaid_revocation_failures"] += 1
                    continue

                remove_request = ItemRemoveRequest(access_token=decrypted_token)
                client.item_remove(remove_request)
                cleanup_results["plaid_tokens_revoked"] += 1
                print(f"Successfully revoked Plaid token (hidden)")
            except Exception as e:
                cleanup_results["plaid_revocation_failures"] += 1
                print(f"Failed to revoke Plaid token (hidden): {str(e)}")
                # Continue with deletion even if Plaid revocation fails

        # Step 2: Database cleanup within transaction
        print("Step 2: Starting database transaction...")

        try:
            # Manual cleanup for tables without CASCADE or where CASCADE might not work
            print("Deleting Goals...")
            goals_result = await db.execute(
                delete(Goals).where(Goals.user_id == user_id)
            )
            print(f"Deleted {goals_result.rowcount} goals")

            print("Deleting PreferredBudgetVis...")
            vis_result = await db.execute(
                delete(PreferredBudgetVis).where(PreferredBudgetVis.user_id == user_id)
            )
            print(f"Deleted {vis_result.rowcount} visualization preferences")

            print("Deleting PlaidTokens...")
            tokens_delete_result = await db.execute(
                delete(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
            )
            print(f"Deleted {tokens_delete_result.rowcount} Plaid tokens from database")

            # Delete group memberships manually (this was causing the foreign key violation)
            print("Deleting group memberships...")
            grp_members_result = await db.execute(
                delete(GrpMembers).where(GrpMembers.user_id == user_id)
            )
            print(f"Deleted {grp_members_result.rowcount} group memberships")

            # Delete the main user record (this will CASCADE delete all related records)
            print("Deleting User record (this will cascade delete related data)...")
            user_result = await db.execute(
                delete(User).where(User.firebase_uid == firebase_uid)
            )

            if user_result.rowcount == 0:
                raise HTTPException(status_code=404, detail="User not found during deletion")

            # Commit the transaction
            await db.commit()
            cleanup_results["database_cleanup"] = "success"

            print(f"Successfully deleted user {user_id} and all associated data")

            return {
                "message": "User account successfully deleted",
                "user_id": user_id,
                "cleanup_summary": {
                    "plaid_tokens_revoked": cleanup_results["plaid_tokens_revoked"],
                    "plaid_revocation_failures": cleanup_results["plaid_revocation_failures"],
                    "database_cleanup": "completed",
                    "cascaded_deletions": [
                        "budgets", "debt_repayment_goals", "advisor_relationships",
                        "client_relationships", "group_memberships", "owned_groups",
                        "user_invitations", "conversation_participations", "messages",
                        "group_invite_links", "group_shared_accounts"
                    ]
                }
            }

        except Exception as db_error:
            await db.rollback()
            cleanup_results["database_cleanup"] = f"failed: {str(db_error)}"
            print(f"Database deletion failed: {str(db_error)}")
            raise HTTPException(
                status_code=500,
                detail=f"Database deletion failed: {str(db_error)}"
            )

    except HTTPException:
        raise
    except Exception as e:
        print(f"Unexpected error during user deletion: {str(e)}")
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Unexpected error during user deletion: {str(e)}"
        )