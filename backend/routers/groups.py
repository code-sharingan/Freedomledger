from fastapi import APIRouter, Depends, HTTPException, Query, status
from Database import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from typing import List, Dict, Any
from auth import get_current_user_firebase_uid
from Models import Groups , GrpMembers ,User, UserInvitation, PlaidTokens, GroupSharedAccount
from schemas import GroupCreate,GroupOut,GroupUpdate, SharedAccount, GroupSharedAccountCreate, GroupSharedAccountOut
from user_helpers import get_or_create_user_from_firebase_uid
from datetime import datetime, timezone
import secrets
from sqlalchemy import select, update
from typing import List
from datetime import datetime, timedelta, timezone
from Models import Conversations, ConversationParticipant
from Models import Groups, GrpMembers, User, GroupInviteLink 
from schemas import InviteLinkCreate, InviteLinkOut
from plaid_client import client
from token_encryption import decrypt_plaid_token
router = APIRouter(prefix="/group", tags=["group"])
#-------------------helpers-------------------------

#this method checks if the group exists in the database and accordingly returns the group or raises 404
async def _get_group_or_404( group_id: int , db: AsyncSession = Depends(get_db)) -> Groups:
    result = await db.execute(select(Groups).where(Groups.group_id == group_id))
    group = result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return group

# this method checks if a user exists or not:
async def _ensure_user_exists(user_id: int , db: AsyncSession = Depends(get_db)) -> None:
    result = await db.execute(select(User.id).where(User.id == user_id))
    exists = result.scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=404, detail="User not found")

async def _get_user_with_firebase_uid(firebase_uid: str, db: AsyncSession = Depends(get_db)) -> User:
    result = await db.execute(select(User).where(User.firebase_uid == firebase_uid))
    user = result.scalars().first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user

#this ensures that the user is an owner of the group if not raises an exception
async def _ensure_group_member_or_owner(db:AsyncSession, group_id: int, firebase_uid: str) -> None:
    group = await _get_group_or_404(group_id, db)
    user = await _get_user_with_firebase_uid(firebase_uid, db)
    if group.owner_id == user.id:
        return
    raise HTTPException(status_code=403, detail="Only group owner can do this action")


async def _add_member_if_needed(db: AsyncSession, group_id: int, user_id: int)-> None:
    res = await db.execute(
        select(GrpMembers).where(GrpMembers.group_id == group_id, GrpMembers.user_id == user_id)
    )
    if not res.scalars().first():
        db.add(GrpMembers(group_id=group_id, user_id=user_id))

def _new_code()->str:
    return secrets.token_urlsafe(7).upper()

async def _get_account_details_from_token(plaid_token: str, account_last4: str) -> dict:
    """Get detailed account information from Plaid token and account mask"""
    try:
        from plaid.model.accounts_get_request import AccountsGetRequest
        request = AccountsGetRequest(access_token=plaid_token)
        response = client.accounts_get(request)
        accounts_data = response.to_dict()
        
        # Get institution name
        institution_name = accounts_data.get('item', {}).get('institution_id', 'Unknown Bank')
        
        # Find the account matching the last4 digits
        for account in accounts_data.get('accounts', []):
            account_mask = account.get('mask', '')
            # Match by mask (last 4 digits)
            if account_mask == account_last4:
                return {
                    'account_id': account['account_id'],
                    'account_name': account['name'],
                    'account_type': account['type'],
                    'account_subtype': account.get('subtype', ''),
                    'current_balance': account['balances']['current'],
                    'available_balance': account['balances'].get('available'),
                    'currency': account['balances'].get('iso_currency_code', 'USD'),
                    'mask': account_mask,
                    'institution_name': institution_name
                }
        
        # If no exact mask match found, return basic info
        return {
            'account_name': f'Account ending in {account_last4}',
            'account_type': 'unknown',
            'account_subtype': '',
            'current_balance': None,
            'available_balance': None,
            'currency': 'USD',
            'mask': account_last4,
            'institution_name': institution_name
        }
        
    except Exception as e:
        print(f"Error fetching account details for mask {account_last4}: {e}")
        # Return fallback data
        return {
            'account_name': f'Account ending in {account_last4}',
            'account_type': 'unknown',
            'account_subtype': '',
            'current_balance': None,
            'available_balance': None,
            'currency': 'USD',
            'mask': account_last4,
            'institution_name': 'Unknown Bank'
        }


async def _resolve_plaid_account(firebase_uid: str, plaid_account_id: str, db: AsyncSession) -> tuple[str, str]:
    """Resolve a plaid_account_id to the actual plaid_token and account_last4"""
    # Get user's Plaid token objects (we need both token and IV)
    result = await db.execute(
        select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
    )
    token_objects = result.scalars().all()

    if not token_objects:
        raise HTTPException(status_code=400, detail="No linked accounts found for user")

    # Check each token to find the account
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
            accounts_data = response.to_dict()
            
            # Check if the account ID exists in this token's accounts
            for account in accounts_data['accounts']:
                if account['account_id'] == plaid_account_id:
                    # Found the account! Extract the mask (last 4 digits)
                    account_mask = account.get('mask', '')
                    if not account_mask:
                        # Fallback: try to extract from account number if available
                        account_number = account.get('account', {}).get('account_number', '')
                        if len(account_number) >= 4:
                            account_mask = account_number[-4:]
                        else:
                            account_mask = '****'  # Fallback value
                    
                    return decrypted_token, account_mask

        except Exception as e:
            # Log error but continue checking other tokens
            print(f"Error checking token (hidden): {e}")
            continue
    
    # Account not found in any of the user's tokens
    raise HTTPException(status_code=400, detail=f"Account {plaid_account_id} not found in user's linked accounts")


async def _validate_account_ownership(firebase_uid: str, shared_accounts: List[SharedAccount], db: AsyncSession) -> List[str]:
    """Validate that the user owns all the accounts they want to share"""
    if not shared_accounts:
        return []
    
    # Get user's Plaid token objects (we need both token and IV)
    result = await db.execute(
        select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid)
    )
    token_objects = result.scalars().all()

    if not token_objects:
        raise HTTPException(status_code=400, detail="No linked accounts found for user")

    invalid_accounts = []

    for shared_account in shared_accounts:
        account_found = False

        # Check each token to see if the account belongs to this user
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
                accounts_data = response.to_dict()
                
                # Check if the account ID exists in this token's accounts
                for account in accounts_data['accounts']:
                    if account['account_id'] == shared_account.plaid_account_id:
                        account_found = True
                        break
                        
                if account_found:
                    break
                    
            except Exception as e:
                # Log error but continue checking other tokens
                continue
        
        if not account_found:
            invalid_accounts.append(shared_account.plaid_account_id)
    
    return invalid_accounts



#---------------------- routes for groups ---------------------------

@router.post("/")
async def create_group(payload: GroupCreate, db: AsyncSession = Depends(get_db)):
    await _ensure_user_exists(payload.owner_id,db)
    group = Groups(owner_id = payload.owner_id , group_name = payload.group_name)
    db.add(group)
    await db.commit()
    await db.refresh(group)
    
    # Automatically add the group creator as a member
    print(f"DEBUG: Adding group creator {payload.owner_id} as member of group {group.group_id}")
    creator_member = GrpMembers(group_id=group.group_id, user_id=payload.owner_id)
    db.add(creator_member)
    
    # Auto-create group conversation when group is created
    from Models import Conversations, ConversationParticipant
    
    # Get owner's firebase_uid
    owner_result = await db.execute(select(User).where(User.id == payload.owner_id))
    owner = owner_result.scalars().first()
    
    if owner:
        # Create group conversation
        group_conversation = Conversations(
            kind='group',
            group_id=group.group_id
        )
        db.add(group_conversation)
        await db.commit()
        await db.refresh(group_conversation)
        
        # Add owner as admin participant
        participant = ConversationParticipant(
            conversation_id=group_conversation.id,
            user_id=owner.firebase_uid,
            role="admin",
            joined_at=datetime.now(timezone.utc)
        )
        db.add(participant)
        await db.commit()
    
    return group


#------------ User's groups and invitations

@router.get("/me", response_model=List[GroupOut])
async def get_user_groups(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all groups where the user is owner or member"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        print(f"User found: ID={user.id}, firebase_uid={firebase_uid}")
        
        # Use a single query with OR condition to get groups where user is owner OR member
        from sqlalchemy import or_
        query = select(Groups).where(
            or_(
                Groups.owner_id == user.id,
                Groups.group_id.in_(
                    select(GrpMembers.group_id).where(GrpMembers.user_id == user.id)
                )
            )
        )
        
        result = await db.execute(query)
        groups = result.scalars().all()
        
        print(f"Found {len(groups)} groups for user {firebase_uid}")
        for group in groups:
            print(f"Group: {group.group_id} - {group.group_name} (owner_id: {group.owner_id})")
        
        # Convert to response format
        serialized_groups = []
        for group in groups:
            group_dict = {
                'group_id': group.group_id,
                'owner_id': group.owner_id,
                'group_name': group.group_name,
                'date_created': group.date_created
            }
            validated_group = GroupOut(**group_dict)
            serialized_groups.append(validated_group)
        
        return serialized_groups
        
    except Exception as e:
        print(f"Error in get_user_groups: {e}")
        print(f"Firebase UID: {firebase_uid}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")

@router.get("/{group_id}", response_model=GroupOut)
async def get_group(group_id: int, db: AsyncSession = Depends(get_db)):
    return await _get_group_or_404(group_id, db)

#changes group name
@router.patch("/{group_id}", response_model=GroupOut)
async def update_group(group_id: int, payload: GroupUpdate, db: AsyncSession = Depends(get_db)):
    group = await _get_group_or_404(group_id, db)
    group.group_name = payload.group_name

    await db.commit()
    await db.refresh(group)
    return group

@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(group_id: int, db: AsyncSession = Depends(get_db)):
    # ensure group exists first
    await _get_group_or_404(group_id, db)
    await db.execute(delete(Groups).where(Groups.group_id == group_id))
    await db.commit()
    return




# ------------ routes for managing members
@router.post("/{group_id}/members", status_code=status.HTTP_201_CREATED)
async def add_member(group_id: int, user_id: int, db: AsyncSession = Depends(get_db)):
    await _get_group_or_404(group_id, db)
    await _ensure_user_exists(user_id, db)
    member = GrpMembers(group_id=group_id, user_id=user_id)
    db.add(member)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        # Composite PK (group_id, user_id) prevents duplicates
        return {"message": "Member already exists"}
    return {"message": "Member added"}


@router.get("/{group_id}/members", response_model=List[int])
async def list_members(group_id: int, db: AsyncSession = Depends(get_db)):
    await _get_group_or_404(group_id, db)

    result = await db.execute(select(GrpMembers.user_id).where(GrpMembers.group_id == group_id))
    return [row[0] for row in result.all()]


@router.delete("/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(group_id: int, user_id: int, db: AsyncSession = Depends(get_db)):
    await _get_group_or_404(group_id, db)

    await db.execute(
        delete(GrpMembers).where(GrpMembers.group_id == group_id, GrpMembers.user_id == user_id)
    )
    await db.commit()
    return

#------------ Group invitations

@router.post("/{group_id}/invite")
async def create_group_invite(
    group_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Create an invitation code for users to join a group"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    group = await _get_group_or_404(group_id, db)
    
    # Check if user is the owner or a member of the group
    if group.owner_id != user.id:
        # Check if user is a member
        member_result = await db.execute(
            select(GrpMembers).where(
                GrpMembers.group_id == group_id,
                GrpMembers.user_id == user.id
            )
        )
        if not member_result.scalars().first():
            raise HTTPException(status_code=403, detail="Only group owner or members can create invites")
    
    # Generate invitation code
    invitation_code = f"group_{group_id}_{user.id}_{hash(f'{group_id}{user.id}')}"[:50]
    
    # Add invitation to user's invitations
    new_invitation = UserInvitation(
        user_id=user.id,
        invitation=invitation_code
    )
    db.add(new_invitation)
    
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Failed to create invitation")
    
    return {
        "message": "Group invitation created successfully",
        "invitation_code": invitation_code,
        "group_name": group.group_name,
        "group_id": group.group_id
    }

@router.post("/join/{invitation_code}")
async def join_group_by_invitation(
    invitation_code: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Join a group using an invitation code"""
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    # Parse invitation code to get group_id
    if not invitation_code.startswith("group_"):
        raise HTTPException(status_code=400, detail="Invalid invitation code format")
    
    try:
        group_id = int(invitation_code.split("_")[1])
    except (IndexError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid invitation code format")
    
    # Verify invitation exists
    invitation_result = await db.execute(
        select(UserInvitation).where(UserInvitation.invitation == invitation_code)
    )
    invitation = invitation_result.scalars().first()
    
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found or expired")
    
    # Verify group exists
    group = await _get_group_or_404(group_id, db)
    
    # Check if user is already a member
    existing_member = await db.execute(
        select(GrpMembers).where(
            GrpMembers.group_id == group_id,
            GrpMembers.user_id == user.id
        )
    )
    
    if existing_member.scalars().first():
        return {
            "message": "You are already a member of this group",
            "group_name": group.group_name,
            "group_id": group.group_id
        }
    
    # Add user to group
    new_member = GrpMembers(group_id=group_id, user_id=user.id)
    db.add(new_member)
    
    await db.commit()
    
    # Auto-create or update group conversation
    from Models import Conversations, ConversationParticipant
    
    # Check if group conversation already exists
    conv_result = await db.execute(
        select(Conversations).where(
            Conversations.group_id == group_id,
            Conversations.kind == 'group'
        )
    )
    group_conversation = conv_result.scalars().first()
    
    if not group_conversation:
        # Create new group conversation
        group_conversation = Conversations(
            kind='group',
            group_id=group_id
        )
        db.add(group_conversation)
        await db.commit()
        await db.refresh(group_conversation)
        
        # Add all group members as participants
        members_result = await db.execute(
            select(User).join(GrpMembers).where(GrpMembers.group_id == group_id)
        )
        all_members = members_result.scalars().all()
        
        current_time = datetime.now(timezone.utc)
        for member in all_members:
            participant = ConversationParticipant(
                conversation_id=group_conversation.id,
                user_id=member.firebase_uid,
                role="admin" if member.id == group.owner_id else "member",
                joined_at=current_time
            )
            db.add(participant)
    else:
        # Add new member to existing group conversation
        participant = ConversationParticipant(
            conversation_id=group_conversation.id,
            user_id=user.firebase_uid,
            role="member",
            joined_at=datetime.now(timezone.utc)
        )
        db.add(participant)
    
    await db.commit()
    
    return {
        "message": "Successfully joined the group",
        "group_name": group.group_name,
        "group_id": group.group_id,
        "conversation_created": True
    }






#discord style user invitation routes for group


@router.post("/me/{group_id}/invite-links", response_model=InviteLinkOut, status_code=status.HTTP_201_CREATED)
async def create_invite_link(
    group_id: int,
    body: InviteLinkCreate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db),
):
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    await _ensure_group_member_or_owner(db, group_id, firebase_uid)
    expires_at = None
    if body.expires_in_hours:
        expires_at = datetime.now(timezone.utc) + timedelta(hours=body.expires_in_hours)
    code = _new_code()
    exists = await db.execute(select(GroupInviteLink).where(GroupInviteLink.code == code))
    while exists.scalars().first():
        code = _new_code()
    link = GroupInviteLink(
        group_id=group_id,
        inviter_id=firebase_uid,
        max_uses=body.max_uses,
        expires_at=expires_at,
        code=code)
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return InviteLinkOut(id=link.id, group_id=link.group_id, inviter_id=link.inviter_id, code=link.code, max_uses=link.max_uses, uses=link.uses, created_at=link.created_at, expires_at=link.expires_at)


#helper route to see the code belongs to which group and how many uses are left
@router.get("/invite-links/{code}", response_model=InviteLinkOut)
async def preview_invite_link(
    code: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Public preview: see which group the link points to and remaining uses (no auth required).
    """
    res = await db.execute(select(GroupInviteLink).where(GroupInviteLink.code == code))
    link = res.scalars().first()
    if not link:
        raise HTTPException(status_code=404, detail="Invite link not found")

    return InviteLinkOut(
        id=link.id, group_id=link.group_id, inviter_id=link.inviter_id,
        code=link.code, max_uses=link.max_uses, uses=link.uses,
        created_at=link.created_at, expires_at=link.expires_at
    )

    
@router.post("/me/join/{code}", status_code=status.HTTP_200_OK)
async def join_group_by_invite_link(
    code: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db),
):
    user=await get_or_create_user_from_firebase_uid(firebase_uid, db)
    link = (await db.execute(select(GroupInviteLink).where(GroupInviteLink.code == code))).scalars().first()
    if not link:
        raise HTTPException(status_code=404, detail="Invite link not found")
    now = datetime.now(timezone.utc)
    if link.expires_at and link.expires_at < now:
        raise HTTPException(status_code=400, detail="Invite link has expired")
    if link.max_uses and link.max_uses <= link.uses:
        raise HTTPException(status_code=400, detail="Invite link has reached max uses")
    
    # Check if user is trying to join their own group
    group = await _get_group_or_404(link.group_id, db)
    if group.owner_id == user.id:
        return {
            "message": "You are already the owner of this group",
            "group_id": link.group_id,
            "shared_accounts_received": 0
        }
    await _add_member_if_needed(db, link.group_id, user.id)
    link.uses += 1
    
    # Handle shared accounts if they exist for this invite code
    # Import the functions from group_invites module
    from routers.group_invites import _decode_invite_accounts, _store_user_shared_accounts
    
    # Get shared accounts from invite and store them if they exist
    invite_metadata = _decode_invite_accounts(code)
    shared_accounts = invite_metadata.get("shared_accounts", [])
    print(f"DEBUG groups.py: Found invite metadata: {invite_metadata}")
    print(f"DEBUG groups.py: Extracted {len(shared_accounts)} shared accounts")
    
    if shared_accounts:
        # Store the account sharing relationship under the inviter's ID (the person sharing the accounts)
        print(f"DEBUG groups.py: Storing {len(shared_accounts)} shared accounts for group {link.group_id}, user {link.inviter_id}")
        _store_user_shared_accounts(link.group_id, link.inviter_id, shared_accounts)
    
    await db.commit()
    
#after adding the user to the group we also have to add him to the conversation
    conv = (await db.execute(select(Conversations).where(Conversations.group_id == link.group_id, Conversations.kind == 'group'))).scalars().first()   
    if not conv:
        conv = Conversations(kind='group', group_id=link.group_id)
        db.add(conv)
        await db.commit()
        await db.refresh(conv)
        members = (await db.execute(select(User).join(GrpMembers).where(GrpMembers.group_id == link.group_id))).scalars().all()
        for m in members:
            db.add(ConversationParticipant(conversation_id=conv.id, user_id=m.firebase_uid, 
                                           role="admin" if m.id == (await _get_group_or_404(link.group_id, db)).owner_id else "member", joined_at=datetime.now(timezone.utc)))
        
    else: 
        db.add(ConversationParticipant(conversation_id=conv.id, user_id=user.firebase_uid, role="member", joined_at=datetime.now(timezone.utc)))
    await db.commit()

    # Return success message with shared accounts info
    message = "Successfully joined the group"
    if shared_accounts:
        message += f" and received {len(shared_accounts)} shared accounts"
    
    return {
        "message": message,
        "group_id": link.group_id,
        "shared_accounts_received": len(shared_accounts) if shared_accounts else 0
    }

@router.delete("/me/{group_id}/invite-links/{code}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invite_link(
    group_id: int,
    code: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db),
):
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    await _ensure_group_member_or_owner(db, group_id, user.id)

    res = await db.execute(
        select(GroupInviteLink).where(GroupInviteLink.group_id == group_id, GroupInviteLink.code == code)
    )
    link = res.scalars().first()
    if not link:
        raise HTTPException(status_code=404, detail="Invite link not found")

    await db.delete(link)
    await db.commit()
    return


@router.post("/me/{group_id}/leave")
async def leave_group(group_id: int, firebase_uid: str = Depends(get_current_user_firebase_uid), db: AsyncSession = Depends(get_db)):
    user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    group = await _get_group_or_404(group_id, db)
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    res = (await db.execute(select(GrpMembers).where(GrpMembers.group_id == group_id, GrpMembers.user_id == user.id))).scalars().first()
    if not res:
        raise HTTPException(status_code=404, detail="You are not a member of this group")
    await db.delete(res)
    await db.commit()
    #removing the user from the conversation as well
    conv = (await db.execute(select(Conversations).where(Conversations.group_id == group_id, Conversations.kind == 'group'))).scalars().first()
    # IF THERE is no conversation then we do not have to remove the user from the conversation and hence we can carry on
    if not conv:
        return
    db.execute(delete(ConversationParticipant).where(ConversationParticipant.conversation_id == conv.id, ConversationParticipant.user_id == user.id))
    await db.commit()       
    return


@router.post("/me/{group_id}/remove/{user_id}")
async def remove_member(group_id: int, user_id: int , firebase_uid: str = Depends(get_current_user_firebase_uid), db: AsyncSession = Depends(get_db)):
    removee=  get_or_create_user_from_firebase_uid(user_id, db)
    user = get_or_create_user_from_firebase_uid(firebase_uid, db)
    group = await _get_group_or_404(group_id, db)
    await _ensure_group_member_or_owner(db, group_id, user.id)
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    res = (await db.execute(select(GrpMembers).where(GrpMembers.group_id == group_id, GrpMembers.user_id == user.id))).scalars().first()
    if not res:
        raise HTTPException(status_code=404, detail="user not part of the group")
    await db.delete(res)
    await db.commit()
    conv = (await db.execute(select(Conversations).where(Conversations.group_id == group_id, Conversations.kind == 'group'))).scalars().first()
    # IF THERE is no conversation then we do not have to remove the user from the conversation and hence we can carry on
    if not conv:
        return
    db.execute(delete(ConversationParticipant).where(ConversationParticipant.conversation_id == conv.id, ConversationParticipant.user_id == user.id))
    await db.commit()       
    return


# ------------ Group Shared Accounts Routes

@router.post("/{group_id}/shared-accounts", response_model=GroupSharedAccountOut, status_code=status.HTTP_201_CREATED)
async def add_shared_account(
    group_id: int,
    payload: GroupSharedAccountCreate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Add a shared account to a group"""
    try:
        print(f"DEBUG: add_shared_account called with group_id={group_id}, payload={payload.dict()}, firebase_uid={firebase_uid}")
        
        # Verify group exists and user is a member
        group = await _get_group_or_404(group_id, db)
        print(f"DEBUG: Group found: {group.group_id}, owner_id={group.owner_id}")
        
        user = await _get_user_with_firebase_uid(firebase_uid, db)
        print(f"DEBUG: User found: id={user.id}, firebase_uid={user.firebase_uid}")
        
        # Check if user is owner or member of the group
        if group.owner_id != user.id:
            member_result = await db.execute(
                select(GrpMembers).where(
                    GrpMembers.group_id == group_id,
                    GrpMembers.user_id == user.id
                )
            )
            member = member_result.scalars().first()
            print(f"DEBUG: Member check result: {member}")
            if not member:
                raise HTTPException(status_code=403, detail="Only group members can add shared accounts")
        
        print(f"DEBUG: About to resolve plaid account: {payload.plaid_account_id}")
        # Resolve plaid_account_id to actual plaid_token and account_last4
        try:
            plaid_token, account_last4 = await _resolve_plaid_account(firebase_uid, payload.plaid_account_id, db)
            print(f"DEBUG: Resolved plaid account: token=(hidden), last4={account_last4}")
        except HTTPException as he:
            print(f"DEBUG: HTTPException in _resolve_plaid_account: {he.detail}")
            raise
        except Exception as e:
            print(f"DEBUG: Unexpected error in _resolve_plaid_account: {str(e)}")
            raise HTTPException(status_code=500, detail=f"Failed to resolve account information: {str(e)}")
        
        # Create the shared account with resolved values
        shared_account = GroupSharedAccount(
            group_id=group_id,
            added_by=firebase_uid,
            plaid_token=plaid_token,
            account_last4=account_last4
        )
        
        db.add(shared_account)
        await db.commit()
        await db.refresh(shared_account)
        
        print(f"DEBUG: Successfully created shared account with id={shared_account.id}")
        
        # Get account details from Plaid to enrich the response
        account_details = await _get_account_details_from_token(plaid_token, account_last4)
        
        # Create enriched response
        enriched_response = {
            "id": shared_account.id,
            "group_id": shared_account.group_id,
            "added_by": shared_account.added_by,
            "account_details": account_details
        }
        
        return enriched_response
    
    except Exception as e:
        print(f"ERROR in add_shared_account: {type(e).__name__}: {str(e)}")
        import traceback
        traceback.print_exc()
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@router.get("/{group_id}/shared-accounts", response_model=List[GroupSharedAccountOut])
async def get_group_shared_accounts(
    group_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all shared accounts for a group"""
    # Verify group exists and user is a member
    group = await _get_group_or_404(group_id, db)
    user = await _get_user_with_firebase_uid(firebase_uid, db)
    
    # Check if user is owner or member of the group
    if group.owner_id != user.id:
        member_result = await db.execute(
            select(GrpMembers).where(
                GrpMembers.group_id == group_id,
                GrpMembers.user_id == user.id
            )
        )
        if not member_result.scalars().first():
            raise HTTPException(status_code=403, detail="Only group members can view shared accounts")
    
    # Get all shared accounts for the group
    result = await db.execute(
        select(GroupSharedAccount).where(GroupSharedAccount.group_id == group_id)
    )
    shared_accounts = result.scalars().all()
    
    # Enrich each account with Plaid details
    enriched_accounts = []
    for acc in shared_accounts:
        # Get account details from Plaid
        account_details = await _get_account_details_from_token(acc.plaid_token, acc.account_last4)
        
        # Create enriched response
        enriched_account = {
            "id": acc.id,
            "group_id": acc.group_id,
            "added_by": acc.added_by,
            "account_details": account_details
        }
        enriched_accounts.append(enriched_account)
    
    return enriched_accounts


@router.delete("/{group_id}/shared-accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_shared_account(
    group_id: int,
    account_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Remove a shared account from a group"""
    # Verify group exists and user is a member
    group = await _get_group_or_404(group_id, db)
    user = await _get_user_with_firebase_uid(firebase_uid, db)
    
    # Get the shared account
    result = await db.execute(
        select(GroupSharedAccount).where(
            GroupSharedAccount.id == account_id,
            GroupSharedAccount.group_id == group_id
        )
    )
    shared_account = result.scalars().first()
    
    if not shared_account:
        raise HTTPException(status_code=404, detail="Shared account not found")
    
    # Check if user can remove this account (owner, or the person who added it)
    if group.owner_id != user.id and shared_account.added_by != firebase_uid:
        raise HTTPException(status_code=403, detail="Only group owner or account adder can remove shared accounts")
    
    # Remove the shared account
    await db.execute(
        delete(GroupSharedAccount).where(GroupSharedAccount.id == account_id)
    )
    await db.commit()
    
    return


@router.get("/{group_id}/shared-accounts/{account_id}", response_model=GroupSharedAccountOut)
async def get_shared_account(
    group_id: int,
    account_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific shared account by ID"""
    # Verify group exists and user is a member
    group = await _get_group_or_404(group_id, db)
    user = await _get_user_with_firebase_uid(firebase_uid, db)
    
    # Check if user is owner or member of the group
    if group.owner_id != user.id:
        member_result = await db.execute(
            select(GrpMembers).where(
                GrpMembers.group_id == group_id,
                GrpMembers.user_id == user.id
            )
        )
        if not member_result.scalars().first():
            raise HTTPException(status_code=403, detail="Only group members can view shared accounts")
    
    # Get the specific shared account
    result = await db.execute(
        select(GroupSharedAccount).where(
            GroupSharedAccount.id == account_id,
            GroupSharedAccount.group_id == group_id
        )
    )
    shared_account = result.scalars().first()
    
    if not shared_account:
        raise HTTPException(status_code=404, detail="Shared account not found")
    
    return shared_account


