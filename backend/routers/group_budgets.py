from fastapi import APIRouter, Depends, HTTPException, Query, status
from Database import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from typing import List, Dict, Any
from auth import get_current_user_firebase_uid
from Models import Groups , GrpMembers ,User, UserInvitation, PlaidTokens, GroupSharedAccount , GroupBudget
from schemas import GroupCreate,GroupOut,GroupUpdate, SharedAccount, GroupSharedAccountCreate, GroupSharedAccountOut, GroupBudgetCreate, GroupBudgetUpdate, GroupBudgetOut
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
router = APIRouter(prefix="/group-budgets", tags=["group-budgets"])


#-----------helper methods------------------------------------------


async def _get_group_budget_or_404(budget_id: int, db: AsyncSession = Depends(get_db)) -> GroupBudget:
    result = await db.execute(select(GroupBudget).where(GroupBudget.id == budget_id))
    budget = result.scalars().first()
    if budget is None:
        raise HTTPException(status_code=404, detail="Group budget not found")
    return budget




async def _get_group_or_404( group_id: int , db: AsyncSession = Depends(get_db)) -> Groups:
    result = await db.execute(select(Groups).where(Groups.group_id == group_id))
    group = result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return group

async def _get_user_with_firebase_uid(firebase_uid: str, db: AsyncSession = Depends(get_db)) -> User:
    result = await db.execute(select(User).where(User.firebase_uid == firebase_uid))
    user = result.scalars().first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user

async def _ensure_group_member(db: AsyncSession, group_id: int, firebase_uid: str) -> User:
    group = await _get_group_or_404(group_id, db)
    user = await _get_user_with_firebase_uid(firebase_uid, db)

    # Check if user is the owner
    if group.owner_id == user.id:
        return user

    # Check if user is a member
    result = await db.execute(
        select(GrpMembers).where(
            GrpMembers.group_id == group_id,
            GrpMembers.user_id == user.id
        )
    )
    membership = result.scalars().first()
    if membership is None:
        raise HTTPException(status_code=403, detail="User is not a member of this group")

    return user

async def _ensure_budget_creator_or_group_owner(
    db: AsyncSession,
    budget: GroupBudget,
    firebase_uid: str
) -> User:
    user = await _get_user_with_firebase_uid(firebase_uid, db)

    # Check if user is the budget creator
    if budget.created_by == user.id:
        return user

    # Check if user is the group owner
    group = await _get_group_or_404(budget.group_id, db)
    if group.owner_id == user.id:
        return user

    raise HTTPException(
        status_code=403,
        detail="Only budget creator or group owner can modify this budget"
    )


# Routes for group budget
@router.post("/", response_model=GroupBudgetOut)
async def create_group_budget(
    budget_data: GroupBudgetCreate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    # Ensure user is a group member
    user = await _ensure_group_member(db, budget_data.group_id, firebase_uid)

    # Check if user already has a budget for this group (unique constraint)
    result = await db.execute(
        select(GroupBudget).where(
            GroupBudget.group_id == budget_data.group_id,
            GroupBudget.created_by == user.id
        )
    )
    existing_budget = result.scalars().first()
    if existing_budget:
        raise HTTPException(
            status_code=409,
            detail="User already has a budget for this group"
        )

    # Create new budget
    new_budget = GroupBudget(
        group_id=budget_data.group_id,
        created_by=user.id,
        title=budget_data.title,
        budget=budget_data.budget
    )

    db.add(new_budget)
    await db.commit()
    await db.refresh(new_budget)

    return new_budget

@router.get("/group/{group_id}", response_model=List[GroupBudgetOut])
async def get_group_budgets(
    group_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    # Ensure user is a group member
    await _ensure_group_member(db, group_id, firebase_uid)

    # Get all budgets for the group
    result = await db.execute(
        select(GroupBudget).where(GroupBudget.group_id == group_id)
    )
    budgets = result.scalars().all()

    return budgets

@router.get("/{budget_id}", response_model=GroupBudgetOut)
async def get_group_budget(
    budget_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    budget = await _get_group_budget_or_404(budget_id, db)

    # Ensure user is a group member
    await _ensure_group_member(db, budget.group_id, firebase_uid)

    return budget

@router.put("/{budget_id}", response_model=GroupBudgetOut)
async def update_group_budget(
    budget_id: int,
    budget_update: GroupBudgetUpdate,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    budget = await _get_group_budget_or_404(budget_id, db)

    # Ensure user can modify this budget
    await _ensure_budget_creator_or_group_owner(db, budget, firebase_uid)

    # Update fields if provided
    if budget_update.title is not None:
        budget.title = budget_update.title
    if budget_update.budget is not None:
        budget.budget = budget_update.budget

    await db.commit()
    await db.refresh(budget)

    return budget

@router.delete("/{budget_id}")
async def delete_group_budget(
    budget_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    budget = await _get_group_budget_or_404(budget_id, db)

    # Ensure user can modify this budget
    await _ensure_budget_creator_or_group_owner(db, budget, firebase_uid)

    await db.execute(delete(GroupBudget).where(GroupBudget.id == budget_id))
    await db.commit()

    return {"message": "Budget deleted successfully"}

@router.get("/group/{group_id}/my-budget", response_model=GroupBudgetOut)
async def get_my_group_budget(
    group_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user = await _ensure_group_member(db, group_id, firebase_uid)

    result = await db.execute(
        select(GroupBudget).where(
            GroupBudget.group_id == group_id,
            GroupBudget.created_by == user.id
        )
    )
    budget = result.scalars().first()

    if not budget:
        raise HTTPException(
            status_code=404,
            detail="No budget found for current user in this group"
        )

    return budget
