from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List
from Database import get_db
from Models import User, Goals, debtrepaymentgoal
from schemas import Goal
from auth import get_current_user_firebase_uid
from user_helpers import get_user_id_from_firebase_uid

router = APIRouter(tags=["goals"])

@router.get("/goals/me", response_model=List[Goal])
async def get_user_goals(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    result = await db.execute(select(Goals).filter(Goals.user_id == user_id))
    goals = result.scalars().all()
    goal_list = []
    
    for goal in goals:
        g = Goal(
            user_id=goal.user_id,
            goal_name=goal.goal_name,
            goal_type=goal.goal_type,
            target_amount=goal.target_amount,
            progress=goal.progress
        )
        goal_list.append(g)
    return goal_list



@router.post("/goals/me")
async def create_user_goal(
    goal: Goal,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    if goal.progress is None:
        goal.progress = 0.00
    
    # Check if goal with same name already exists for this user
    result = await db.execute(
        select(Goals).where(Goals.user_id == user_id, Goals.goal_name == goal.goal_name)
    )
    existing_goal = result.scalars().first()
    if existing_goal:
        raise HTTPException(status_code=400, detail="Goal already created")
    
    new_goal = Goals(
        user_id=user_id,
        goal_name=goal.goal_name,
        goal_type=goal.goal_type,
        target_amount=goal.target_amount,
        progress=goal.progress
    )
    db.add(new_goal)
    await db.commit()
    await db.refresh(new_goal)
    
    return {"message": "Goal created successfully", "goal_id": new_goal.goal_id}



@router.put("/goals/me/{goal_name}/contribute")
async def contribute_to_goal(
    goal_name: str,
    contribution_amount: float,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)

    # Fetch the goal from the Goals table (savings goals)
    result = await db.execute(
        select(Goals).where(Goals.user_id == user_id, Goals.goal_name == goal_name)
    )
    goal = result.scalars().first()

    # If not found in Goals, check the debtrepaymentgoal table (debt-free goals)
    if not goal:
        result = await db.execute(
            select(debtrepaymentgoal).where(debtrepaymentgoal.user_id == user_id, debtrepaymentgoal.goal_name == goal_name)
        )
        goal = result.scalars().first()
        goal_type = 'debt'
    else:
        goal_type = 'savings'

    if not goal:
        raise HTTPException(status_code=404, detail=f"Goal with name {goal_name} not found")

    if contribution_amount <= 0:
        raise HTTPException(status_code=400, detail="Contribution amount must be positive")

    # Update progress
    new_progress = float(goal.progress) + contribution_amount

    # For savings goals, ensure we don't exceed the target
    if goal_type == 'savings' and new_progress > float(goal.target_amount):
        new_progress = float(goal.target_amount)

    # For debt goals, ensure we don't exceed the target (can't pay more than owed)
    if goal_type == 'debt' and new_progress > float(goal.target_amount):
        new_progress = float(goal.target_amount)

    goal.progress = new_progress
    await db.commit()
    await db.refresh(goal)

    return {
        "message": f"Successfully contributed ${contribution_amount} to {goal_name}",
        "new_progress": float(goal.progress),
        "target_amount": float(goal.target_amount),
        "percentage_complete": (float(goal.progress) / float(goal.target_amount)) * 100
    }


@router.delete("/goals/me/{goal_name}")
async def delete_goal(
    goal_name: str,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)

    # Fetch the goal from the Goals table (savings goals)
    result = await db.execute(
        select(Goals).where(Goals.user_id == user_id, Goals.goal_name == goal_name)
    )
    goal = result.scalars().first()

    # If not found in Goals, check the debtrepaymentgoal table (debt-free goals)
    if not goal:
        result = await db.execute(
            select(debtrepaymentgoal).where(debtrepaymentgoal.user_id == user_id, debtrepaymentgoal.goal_name == goal_name)
        )
        goal = result.scalars().first()

    if not goal:
        raise HTTPException(status_code=404, detail=f"Goal with name {goal_name} not found")

    # Delete the goal from the appropriate table
    await db.delete(goal)
    await db.commit()

    return {"message": f"Goal with name {goal_name} deleted successfully"}

