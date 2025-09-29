from fastapi import APIRouter, Depends, HTTPException, status
from Database import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Dict, Any
from auth import get_current_user_firebase_uid
from Models import Groups, GrpMembers, User, GroupInviteLink, PlaidTokens, Conversations, ConversationParticipant
from schemas import SharedAccount, GroupInviteWithAccounts, GroupInvitePreview, SharedAccountsUpdate, GroupSharedAccountsResponse
from user_helpers import get_or_create_user_from_firebase_uid
from datetime import datetime, timezone, timedelta
from plaid_client import client
from token_encryption import decrypt_plaid_token
import json
import secrets

router = APIRouter(prefix="/group-invites", tags=["group-invites"])

# In-memory storage for shared accounts (in production, use Redis or file storage)
# Structure: {f"{group_id}:{user_id}": [list_of_account_ids]}
SHARED_ACCOUNTS_STORE: Dict[str, List[Dict]] = {}

#-------------------helpers-------------------------

async def _get_group_or_404(group_id: int, db: AsyncSession) -> Groups:
    result = await db.execute(select(Groups).where(Groups.group_id == group_id))
    group = result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return group

async def _ensure_group_member_or_owner(db: AsyncSession, group_id: int, firebase_uid: str) -> None:
    group = await _get_group_or_404(group_id, db)
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    if group.owner_id == user.id:
        return
    
    member_result = await db.execute(
        select(GrpMembers).where(
            GrpMembers.group_id == group_id,
            GrpMembers.user_id == user.id
        )
    )
    if not member_result.scalars().first():
        raise HTTPException(status_code=403, detail="Only group owner or members can perform this action")

async def _validate_account_ownership(firebase_uid: str, shared_accounts: List[SharedAccount], db: AsyncSession) -> List[str]:
    """Validate that the user owns all the accounts they want to share"""
    if not shared_accounts:
        return []
    
    result = await db.execute(
        select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
    )
    token_objects = result.scalars().all()

    if not token_objects:
        raise HTTPException(status_code=400, detail="No linked accounts found for user")

    invalid_accounts = []

    for shared_account in shared_accounts:
        account_found = False

        for token_obj in token_objects:
            # Decrypt token before using with Plaid API
            try:
                decrypted_token = decrypt_plaid_token(token_obj.token)
            except Exception as e:
                print(f"Failed to decrypt token: {e}")
                continue

            if not decrypted_token:
                continue
            try:
                from plaid.model.accounts_get_request import AccountsGetRequest
                request = AccountsGetRequest(access_token=decrypted_token)
                response = client.accounts_get(request)
                
                for account in response['accounts']:
                    if account['account_id'] == shared_account.plaid_account_id:
                        account_found = True
                        break
                        
                if account_found:
                    break
                    
            except Exception:
                continue
        
        if not account_found:
            invalid_accounts.append(shared_account.plaid_account_id)
    
    return invalid_accounts

def _encode_invite_with_accounts(group_id: int, inviter_id: int, shared_accounts: List[SharedAccount]) -> str:
    """Create a special invite code that contains account sharing info"""
    base_code = secrets.token_urlsafe(6).upper()
    metadata = {
        "group_id": group_id,
        "inviter_id": inviter_id,
        "shared_accounts": [acc.dict() for acc in shared_accounts],
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    # Store metadata separately keyed by code
    SHARED_ACCOUNTS_STORE[f"invite:{base_code}"] = metadata
    return base_code

def _decode_invite_accounts(code: str) -> Dict[str, Any]:
    """Extract account sharing info from invite code"""
    return SHARED_ACCOUNTS_STORE.get(f"invite:{code}", {})

def _store_user_shared_accounts(group_id: int, user_id: int, shared_accounts: List[Dict]) -> None:
    """Store which accounts a user is sharing in a group"""
    key = f"{group_id}:{user_id}"
    print(f"DEBUG: _store_user_shared_accounts - key: {key}, accounts: {len(shared_accounts)}")
    SHARED_ACCOUNTS_STORE[key] = shared_accounts
    print(f"DEBUG: SHARED_ACCOUNTS_STORE now has keys: {list(SHARED_ACCOUNTS_STORE.keys())}")

def _get_user_shared_accounts(group_id: int, user_id: int) -> List[Dict]:
    """Get which accounts a user is sharing in a group"""
    key = f"{group_id}:{user_id}"
    result = SHARED_ACCOUNTS_STORE.get(key, [])
    print(f"DEBUG: _get_user_shared_accounts - key: {key}, found: {len(result)} accounts")
    print(f"DEBUG: Available keys in store: {list(SHARED_ACCOUNTS_STORE.keys())}")
    return result

#-------------- Group Invites with Account Sharing (No Schema Changes) --------------

@router.post("/{group_id}/invite-with-accounts", status_code=status.HTTP_201_CREATED)
async def create_group_invite_with_accounts(
    group_id: int,
    invite_data: GroupInviteWithAccounts,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Create a group invite with selected bank accounts to share"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Validate group exists and user has permission
    group = await _get_group_or_404(group_id, db)
    await _ensure_group_member_or_owner(db, group_id, firebase_uid)
    
    # Validate client exists
    client_result = await db.execute(select(User).where(User.id == invite_data.client_user_id))
    if not client_result.scalars().first():
        raise HTTPException(status_code=404, detail="Client user not found")
    
    # Validate account ownership if accounts are provided
    if invite_data.shared_accounts:
        invalid_accounts = await _validate_account_ownership(firebase_uid, invite_data.shared_accounts, db)
        if invalid_accounts:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid account IDs: {', '.join(invalid_accounts)}"
            )
    
    # Create invite link with embedded account info
    code = _encode_invite_with_accounts(group_id, user.id, invite_data.shared_accounts)
    
    # Store in existing GroupInviteLink table
    invite_link = GroupInviteLink(
        group_id=group_id,
        inviter_id=firebase_uid,
        code=code,
        max_uses=1,  # Single use for targeted invite
        expires_at=datetime.now(timezone.utc) + timedelta(days=7)
    )
    
    db.add(invite_link)
    await db.commit()
    
    return {
        "message": "Group invitation with accounts created successfully",
        "invite_code": code,
        "group_name": group.group_name,
        "shared_accounts_count": len(invite_data.shared_accounts),
        "target_user_id": invite_data.client_user_id
    }

@router.get("/invite-preview/{code}")
async def preview_group_invite_with_accounts(
    code: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Preview a group invitation with shared accounts info"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Get invite link
    invite_result = await db.execute(
        select(GroupInviteLink, Groups, User).
        join(Groups, GroupInviteLink.group_id == Groups.group_id).
        join(User, GroupInviteLink.inviter_id == User.firebase_uid).
        where(GroupInviteLink.code == code)
    )
    invite_data = invite_result.first()
    
    if not invite_data:
        raise HTTPException(status_code=404, detail="Invite not found")
    
    invite_link, group, inviter = invite_data
    
    # Check if expired
    if invite_link.expires_at and invite_link.expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Invite has expired")
    
    # Get shared accounts info
    invite_metadata = _decode_invite_accounts(code)
    shared_accounts = invite_metadata.get("shared_accounts", [])
    
    return {
        "group_id": group.group_id,
        "group_name": group.group_name,
        "inviter_name": f"{inviter.firstname} {inviter.lastname}",
        "shared_accounts": shared_accounts,
        "shared_accounts_count": len(shared_accounts),
        "expires_at": invite_link.expires_at
    }

@router.post("/join-with-accounts/{code}", status_code=status.HTTP_200_OK)
async def join_group_with_accounts(
    code: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Join a group via invite code and establish account sharing"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Get and validate invite
    invite_result = await db.execute(
        select(GroupInviteLink).where(GroupInviteLink.code == code)
    )
    invite_link = invite_result.scalars().first()
    
    if not invite_link:
        raise HTTPException(status_code=404, detail="Invite not found")
    
    # Check expiration and usage
    now = datetime.now(timezone.utc)
    if invite_link.expires_at and invite_link.expires_at < now:
        raise HTTPException(status_code=400, detail="Invite has expired")
    
    if invite_link.max_uses and invite_link.uses >= invite_link.max_uses:
        raise HTTPException(status_code=400, detail="Invite has been used up")
    
    # Add user to group (reuse existing logic)
    existing_member = await db.execute(
        select(GrpMembers).where(
            GrpMembers.group_id == invite_link.group_id,
            GrpMembers.user_id == user.id
        )
    )
    
    if not existing_member.scalars().first():
        db.add(GrpMembers(group_id=invite_link.group_id, user_id=user.id))
    
    # Get shared accounts from invite and store them
    invite_metadata = _decode_invite_accounts(code)
    print(f"DEBUG: Invite metadata: {invite_metadata}")
    shared_accounts = invite_metadata.get("shared_accounts", [])
    print(f"DEBUG: Extracted shared accounts: {shared_accounts}")
    
    if shared_accounts:
        # Store the account sharing relationship under the inviter's ID (the person sharing the accounts)
        print(f"DEBUG: Storing {len(shared_accounts)} shared accounts for group {invite_link.group_id}, user {invite_link.inviter_id}")
        print(f"DEBUG: Shared accounts: {shared_accounts}")
        _store_user_shared_accounts(invite_link.group_id, invite_link.inviter_id, shared_accounts)
    
    # Update invite usage
    invite_link.uses += 1
    
    # Add to group conversation
    conv_result = await db.execute(
        select(Conversations).where(
            Conversations.group_id == invite_link.group_id,
            Conversations.kind == 'group'
        )
    )
    group_conv = conv_result.scalars().first()
    
    if group_conv:
        existing_participant = await db.execute(
            select(ConversationParticipant).where(
                ConversationParticipant.conversation_id == group_conv.id,
                ConversationParticipant.user_id == user.firebase_uid
            )
        )
        if not existing_participant.scalars().first():
            participant = ConversationParticipant(
                conversation_id=group_conv.id,
                user_id=user.firebase_uid,
                role="member",
                joined_at=now
            )
            db.add(participant)
    
    await db.commit()
    
    return {
        "message": "Successfully joined group with shared accounts",
        "group_id": invite_link.group_id,
        "shared_accounts_received": len(shared_accounts)
    }

@router.get("/{group_id}/shared-accounts")
async def get_group_shared_accounts(
    group_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all accounts shared within a group"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    await _ensure_group_member_or_owner(db, group_id, firebase_uid)
    
    # Get all group members
    members_result = await db.execute(
        select(GrpMembers, User).
        join(User, GrpMembers.user_id == User.id).
        where(GrpMembers.group_id == group_id)
    )
    
    shared_accounts = []
    print(f"DEBUG: Retrieving shared accounts for group {group_id}")
    for member, user_info in members_result.all():
        print(f"DEBUG: Checking member {member.user_id} ({user_info.firstname} {user_info.lastname})")
        user_accounts = _get_user_shared_accounts(group_id, member.user_id)
        print(f"DEBUG: Found {len(user_accounts)} accounts for user {member.user_id}")
        for account in user_accounts:
            print(f"DEBUG: Adding account: {account}")
            shared_accounts.append({
                **account,
                "shared_by_user_id": member.user_id,
                "shared_by_name": f"{user_info.firstname} {user_info.lastname}"
            })
    
    print(f"DEBUG: Total shared accounts found: {len(shared_accounts)}")
    
    return {
        "group_id": group_id,
        "shared_accounts": shared_accounts,
        "total_count": len(shared_accounts)
    }

@router.put("/{group_id}/my-shared-accounts")
async def update_my_shared_accounts(
    group_id: int,
    shared_accounts: List[SharedAccount],
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Update which accounts I'm sharing in this group"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    await _ensure_group_member_or_owner(db, group_id, firebase_uid)
    
    # Validate account ownership
    if shared_accounts:
        invalid_accounts = await _validate_account_ownership(firebase_uid, shared_accounts, db)
        if invalid_accounts:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid account IDs: {', '.join(invalid_accounts)}"
            )
    
    # Update stored shared accounts
    accounts_data = [acc.dict() for acc in shared_accounts]
    _store_user_shared_accounts(group_id, user.id, accounts_data)
    
    return {
        "message": "Shared accounts updated successfully",
        "group_id": group_id,
        "shared_accounts_count": len(shared_accounts)
    }

# Placeholder endpoints for invitation management (these would need proper implementation)
@router.get("/invites/received")
async def get_received_group_invites(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get received group invitations (placeholder)"""
    return []

@router.get("/invites/sent") 
async def get_sent_group_invites(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get sent group invitations (placeholder)"""
    return []

@router.post("/invites/{invite_id}/respond")
async def respond_to_group_invite(
    invite_id: int,
    response: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Respond to group invitation (placeholder)"""
    return {"message": "Response recorded", "status": "success"}