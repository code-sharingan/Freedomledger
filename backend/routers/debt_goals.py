from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List
from Database import get_db
from Models import User, debtrepaymentgoal
from schemas import DebtGoal, DebtGoalReply
from auth import get_current_user_firebase_uid
from user_helpers import get_user_id_from_firebase_uid

router = APIRouter(tags=["debt_goals"])

@router.post("/user/me/goal/debt", response_model=DebtGoalReply)
async def put_debt_goal(
    budget: DebtGoal,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if goal with same name already exists for this user
    q2 = select(debtrepaymentgoal).filter(
        (debtrepaymentgoal.user_id == user_id) & 
        (debtrepaymentgoal.goal_name == budget.goal_name)
    )
    r = await db.execute(q2)
    gl = r.scalars().first()
    if gl:
        raise HTTPException(status_code=400, detail="Goal already created")
    
    debt_goal = debtrepaymentgoal(
        user_id=user_id,
        goal_name=budget.goal_name,
        target_amount=budget.target_amount,
        progress=budget.progress,
        interest_rate=budget.interest_rate,
        interest_type=budget.interest_type,
        start_date=budget.start_date,
        end_date=budget.end_date
    )
    
    db.add(debt_goal)
    await db.commit()
    await db.refresh(debt_goal)
    
    # Update the budget with the correct user_id
    budget.user_id = user_id
    r = DebtGoalReply(debt=budget)
    return r



@router.get("/user/me/goal/debt", response_model=List[DebtGoal])
async def get_debt_goal(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    query = select(debtrepaymentgoal).filter(debtrepaymentgoal.user_id == user_id)
    res = await db.execute(query)
    goals = res.scalars().all()
    goal_list = []
    
    for goal in goals:
        g = DebtGoal(
            user_id=goal.user_id,
            goal_name=goal.goal_name, 
            target_amount=goal.target_amount,
            progress=goal.progress,
            interest_rate=goal.interest_rate,
            interest_type=goal.interest_type,
            start_date=goal.start_date,
            end_date=goal.end_date
        )
        goal_list.append(g)

    return goal_list

