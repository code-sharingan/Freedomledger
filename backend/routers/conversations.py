from fastapi import APIRouter, HTTPException, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete, and_, or_, func
from sqlalchemy.orm import joinedload
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from datetime import datetime, timezone

from Database import get_db
from Models import Conversations, ConversationParticipant, Message, User, Groups
from schemas import UserReturn
from auth import get_current_user_firebase_uid
from user_helpers import get_or_create_user_from_firebase_uid

class ConversationCreate(BaseModel):
    kind: str  # 'direct' or 'group'
    participant_ids: List[str]  # Firebase UIDs
    group_id: Optional[int] = None

class ConversationReturn(BaseModel):
    id: int
    kind: str
    group_id: Optional[int]
    group_name: Optional[str]
    created_at: datetime
    last_message_at: Optional[datetime]
    participants: List[UserReturn]

class MessageCreate(BaseModel):
    body: str

class MessageReturn(BaseModel):
    id: int
    conversation_id: int
    sender_id: str
    sender_name: str
    body: str
    created_at: datetime
    edited_at: Optional[datetime]

router = APIRouter(prefix="/conversations", tags=["conversations"])

async def _get_conversation_or_404(
    conversation_id: int,
    firebase_uid: str,
    db: AsyncSession
) -> Conversations:
    """Get conversation and verify user has access to it"""
    result = await db.execute(
        select(Conversations).where(
            Conversations.id == conversation_id
        ).options(
            joinedload(Conversations.participants),
            joinedload(Conversations.messages)
        )
    )
    conversation = result.scalars().first()
    
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    
    # Check if user is a participant
    user_is_participant = any(
        p.user_id == firebase_uid for p in conversation.participants
    )
    if not user_is_participant:
        raise HTTPException(status_code=403, detail="Access denied to this conversation")
    
    return conversation

@router.post("/", response_model=ConversationReturn)
async def create_conversation(
    conversation_data: ConversationCreate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Create a new conversation"""
    if conversation_data.kind not in ['direct', 'group']:
        raise HTTPException(status_code=400, detail="Conversation kind must be 'direct' or 'group'")
    
    if conversation_data.kind == 'direct' and len(conversation_data.participant_ids) != 1:
        raise HTTPException(status_code=400, detail="Direct conversations must have exactly 1 other participant")
    
    if conversation_data.kind == 'group' and len(conversation_data.participant_ids) < 1:
        raise HTTPException(status_code=400, detail="Group conversations must have at least 1 other participant")
    
    # For direct messages, check if conversation already exists
    if conversation_data.kind == 'direct':
        other_participant = conversation_data.participant_ids[0]
        existing_result = await db.execute(
            select(Conversations).join(ConversationParticipant).where(
                and_(
                    Conversations.kind == 'direct',
                    ConversationParticipant.user_id.in_([firebase_uid, other_participant])
                )
            ).group_by(Conversations.id).having(
                func.count(ConversationParticipant.user_id) == 2
            )
        )
        existing_conversation = existing_result.scalars().first()
        
        if existing_conversation:
            # Return existing conversation instead of creating new one
            participants_result = await db.execute(
                select(User).join(ConversationParticipant).where(
                    ConversationParticipant.conversation_id == existing_conversation.id
                )
            )
            participants = participants_result.scalars().all()
            
            # Get group name if this is a group conversation
            group_name = None
            if existing_conversation.kind == 'group' and existing_conversation.group_id:
                group_result = await db.execute(
                    select(Groups.group_name).where(Groups.group_id == existing_conversation.group_id)
                )
                group_name = group_result.scalar()
            
            return ConversationReturn(
                id=existing_conversation.id,
                kind=existing_conversation.kind,
                group_id=existing_conversation.group_id,
                group_name=group_name,
                created_at=existing_conversation.created_at,
                last_message_at=existing_conversation.last_message_at,
                participants=[
                    UserReturn(
                        id=p.id,
                        firebase_uid=p.firebase_uid,
                        firstname=p.firstname,
                        lastname=p.lastname
                    ) for p in participants
                ]
            )
    
    # Create new conversation
    new_conversation = Conversations(
        kind=conversation_data.kind,
        group_id=conversation_data.group_id
    )
    db.add(new_conversation)
    await db.commit()
    await db.refresh(new_conversation)
    
    # Add current user as participant
    current_time = datetime.now(timezone.utc)
    current_participant = ConversationParticipant(
        conversation_id=new_conversation.id,
        user_id=firebase_uid,
        role="admin" if conversation_data.kind == 'group' else "member",
        joined_at=current_time
    )
    db.add(current_participant)
    
    # Add other participants
    participants = []
    for participant_firebase_uid in conversation_data.participant_ids:
        # Verify participant exists
        participant_user = await get_or_create_user_from_firebase_uid(participant_firebase_uid, db)
        
        participant = ConversationParticipant(
            conversation_id=new_conversation.id,
            user_id=participant_firebase_uid,
            role="member",
            joined_at=current_time
        )
        db.add(participant)
        participants.append(participant_user)
    
    # Add current user to participants list for return
    current_user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    participants.append(current_user)
    
    await db.commit()
    
    # Get group name if this is a group conversation
    group_name = None
    if new_conversation.kind == 'group' and new_conversation.group_id:
        group_result = await db.execute(
            select(Groups.group_name).where(Groups.group_id == new_conversation.group_id)
        )
        group_name = group_result.scalar()
    
    return ConversationReturn(
        id=new_conversation.id,
        kind=new_conversation.kind,
        group_id=new_conversation.group_id,
        group_name=group_name,
        created_at=new_conversation.created_at,
        last_message_at=new_conversation.last_message_at,
        participants=[
            UserReturn(
                id=p.id,
                firebase_uid=p.firebase_uid,
                firstname=p.firstname,
                lastname=p.lastname
            ) for p in participants
        ]
    )

@router.get("/", response_model=List[ConversationReturn])
async def get_user_conversations(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all conversations for the current user"""
    result = await db.execute(
        select(Conversations).join(ConversationParticipant).where(
            ConversationParticipant.user_id == firebase_uid
        ).order_by(Conversations.last_message_at.desc().nullslast(), Conversations.created_at.desc())
    )
    conversations = result.scalars().all()
    
    conversation_returns = []
    for conversation in conversations:
        # Get participants for each conversation
        participants_result = await db.execute(
            select(User).join(ConversationParticipant).where(
                ConversationParticipant.conversation_id == conversation.id
            )
        )
        participants = participants_result.scalars().all()
        
        # Get group name if this is a group conversation
        group_name = None
        if conversation.kind == 'group' and conversation.group_id:
            group_result = await db.execute(
                select(Groups.group_name).where(Groups.group_id == conversation.group_id)
            )
            group_name = group_result.scalar()
        
        conversation_returns.append(ConversationReturn(
            id=conversation.id,
            kind=conversation.kind,
            group_id=conversation.group_id,
            group_name=group_name,
            created_at=conversation.created_at,
            last_message_at=conversation.last_message_at,
            participants=[
                UserReturn(
                    id=p.id,
                    firebase_uid=p.firebase_uid,
                    firstname=p.firstname,
                    lastname=p.lastname
                ) for p in participants
            ]
        ))
    
    return conversation_returns

@router.get("/{conversation_id}/messages", response_model=List[MessageReturn])
async def get_conversation_messages(
    conversation_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(50, le=100),
    offset: int = Query(0, ge=0)
):
    """Get messages from a conversation"""
    # Verify user has access to conversation
    await _get_conversation_or_404(conversation_id, firebase_uid, db)
    
    # Get messages with sender information
    result = await db.execute(
        select(Message, User).join(User, Message.sender_id == User.firebase_uid).where(
            Message.conversation_id == conversation_id
        ).order_by(Message.created_at.desc()).limit(limit).offset(offset)
    )
    
    messages_with_users = result.all()
    
    return [
        MessageReturn(
            id=message.id,
            conversation_id=message.conversation_id,
            sender_id=message.sender_id,
            sender_name=f"{user.firstname} {user.lastname}",
            body=message.body,
            created_at=message.created_at,
            edited_at=message.edited_at
        )
        for message, user in messages_with_users
    ]

@router.post("/{conversation_id}/messages", response_model=MessageReturn)
async def send_message(
    conversation_id: int,
    message_data: MessageCreate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Send a message to a conversation"""
    # Verify user has access to conversation
    conversation = await _get_conversation_or_404(conversation_id, firebase_uid, db)
    
    if not message_data.body.strip():
        raise HTTPException(status_code=400, detail="Message body cannot be empty")
    
    # Create message
    new_message = Message(
        conversation_id=conversation_id,
        sender_id=firebase_uid,
        body=message_data.body.strip()
    )
    db.add(new_message)
    
    # Update conversation's last message time
    conversation.last_message_at = datetime.now(timezone.utc)
    
    await db.commit()
    await db.refresh(new_message)
    
    # Get sender info
    sender = await get_or_create_user_from_firebase_uid(firebase_uid, db)
    
    return MessageReturn(
        id=new_message.id,
        conversation_id=new_message.conversation_id,
        sender_id=new_message.sender_id,
        sender_name=f"{sender.firstname} {sender.lastname}",
        body=new_message.body,
        created_at=new_message.created_at,
        edited_at=new_message.edited_at
    )