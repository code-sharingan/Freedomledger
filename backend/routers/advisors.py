from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload
from sqlalchemy import delete
from typing import List, Optional
from Database import get_db
from Models import User, Advisor, Client, UserInvitation, Goals, debtrepaymentgoal, Budgets, PlaidTokens
from schemas import AdvisorReturn, ClientReturn, ClientIDList, GoalReturn, DebtGoalReturn, BudgetReturn, TransactionReturn, UserReturn
from auth import get_current_user_firebase_uid
from user_helpers import get_user_id_from_firebase_uid

router = APIRouter(prefix="/advisors", tags=["advisors"])

@router.get("/me", response_model=AdvisorReturn)
async def get_current_advisor(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get current advisor info"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if this user is an advisor
    result = await db.execute(
        select(Advisor, User)
        .join(User, Advisor.advisor_id == User.id)
        .where(Advisor.advisor_id == user_id)
    )
    advisor_data = result.first()
    
    if not advisor_data:
        raise HTTPException(status_code=404, detail="User is not registered as an advisor")
    
    advisor, user = advisor_data
    return AdvisorReturn(
        advisor_id=advisor.advisor_id,
        firstname=user.firstname,
        lastname=user.lastname
    )

@router.get("/me/clients/ids", response_model=ClientIDList)
async def get_advisor_client_ids(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get list of client IDs for the current advisor"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Verify user is an advisor
    advisor_result = await db.execute(
        select(Advisor).where(Advisor.advisor_id == user_id)
    )
    advisor = advisor_result.scalars().first()
    
    if not advisor:
        raise HTTPException(status_code=403, detail="User is not registered as an advisor")
    
    # Get all clients for this advisor
    clients_result = await db.execute(
        select(Client.client_id).where(Client.advisor_id == user_id)
    )
    client_ids = clients_result.scalars().all()
    
    return ClientIDList(client_ids=list(client_ids))

@router.get("/me/clients", response_model=List[ClientReturn])
async def get_advisor_clients(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get detailed list of clients for the current advisor"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Verify user is an advisor
    advisor_result = await db.execute(
        select(Advisor).where(Advisor.advisor_id == user_id)
    )
    advisor = advisor_result.scalars().first()
    
    if not advisor:
        raise HTTPException(status_code=403, detail="User is not registered as an advisor")
    
    # Get all clients with their user info for this advisor
    clients_result = await db.execute(
        select(Client, User)
        .join(User, Client.client_id == User.id)
        .where(Client.advisor_id == user_id)
    )
    clients_data = clients_result.all()
    
    clients = []
    for client, user in clients_data:
        clients.append(ClientReturn(
            client_id=client.client_id,
            firstname=user.firstname,
            lastname=user.lastname,
            advisor_id=client.advisor_id
        ))
    
    return clients

@router.post("/register")
async def register_advisor_by_firebase_uid(
    request_data: dict,
    db: AsyncSession = Depends(get_db)
):
    """Register user as advisor using Firebase UID (for signup flow)"""
    firebase_uid = request_data.get("firebase_uid")
    if not firebase_uid:
        raise HTTPException(status_code=400, detail="firebase_uid is required")
    
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if already an advisor
    result = await db.execute(
        select(Advisor).where(Advisor.advisor_id == user_id)
    )
    existing_advisor = result.scalars().first()
    
    if existing_advisor:
        return {"message": "User is already registered as an advisor", "advisor_id": user_id}
    
    # Create advisor record
    new_advisor = Advisor(advisor_id=user_id)
    db.add(new_advisor)
    await db.commit()
    await db.refresh(new_advisor)
    
    return {"message": "Successfully registered as advisor", "advisor_id": user_id}

@router.post("/me/register")
async def register_as_advisor(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Register current user as an advisor"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if already an advisor
    result = await db.execute(
        select(Advisor).where(Advisor.advisor_id == user_id)
    )
    existing_advisor = result.scalars().first()
    
    if existing_advisor:
        raise HTTPException(status_code=400, detail="User is already registered as an advisor")
    
    # Create advisor record
    new_advisor = Advisor(advisor_id=user_id)
    db.add(new_advisor)
    await db.commit()
    await db.refresh(new_advisor)
    
    return {"message": "Successfully registered as advisor", "advisor_id": user_id}

@router.get("/me/client/{client_id}", response_model=ClientReturn)
async def get_specific_client(
    client_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get specific client info if they belong to this advisor"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Verify user is an advisor
    advisor_result = await db.execute(
        select(Advisor).where(Advisor.advisor_id == user_id)
    )
    advisor = advisor_result.scalars().first()
    
    if not advisor:
        raise HTTPException(status_code=403, detail="User is not registered as an advisor")
    
    # Get the specific client if they belong to this advisor
    client_result = await db.execute(
        select(Client, User)
        .join(User, Client.client_id == User.id)
        .where(Client.client_id == client_id, Client.advisor_id == user_id)
    )
    client_data = client_result.first()
    
    if not client_data:
        raise HTTPException(status_code=404, detail="Client not found or not associated with this advisor")
    
    client, user = client_data
    return ClientReturn(
        client_id=client.client_id,
        firstname=user.firstname,
        lastname=user.lastname,
        advisor_id=client.advisor_id
    )

# Helper function to verify advisor-client relationship
async def verify_advisor_client_relationship(advisor_user_id: int, client_id: int, db: AsyncSession):
    """Verify that the advisor is authorized to access this client's data"""
    # Verify user is an advisor
    advisor_result = await db.execute(
        select(Advisor).where(Advisor.advisor_id == advisor_user_id)
    )
    advisor = advisor_result.scalars().first()
    
    if not advisor:
        raise HTTPException(status_code=403, detail="User is not registered as an advisor")
    
    # Verify client belongs to this advisor
    client_result = await db.execute(
        select(Client).where(Client.client_id == client_id, Client.advisor_id == advisor_user_id)
    )
    client = client_result.scalars().first()
    
    if not client:
        raise HTTPException(status_code=404, detail="Client not found or not associated with this advisor")
    
    return True

# Client-specific data endpoints
@router.get("/clients/{client_id}/profile", response_model=UserReturn)
async def get_client_profile(
    client_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get client profile information"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Get client profile
    result = await db.execute(
        select(User).where(User.id == client_id)
    )
    user = result.scalars().first()
    
    if not user:
        raise HTTPException(status_code=404, detail="Client profile not found")
    
    return UserReturn(
        id=user.id,
        firstname=user.firstname,
        lastname=user.lastname,
        firebase_uid=user.firebase_uid
    )

@router.get("/clients/{client_id}/goals", response_model=List[GoalReturn])
async def get_client_goals(
    client_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get client's financial goals"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Get client's goals (excluding debt goals)
    result = await db.execute(
        select(Goals).where(Goals.user_id == client_id, Goals.goal_type != 'debt_free')
    )
    goals = result.scalars().all()
    
    return [GoalReturn(
        goal_name=goal.goal_name,
        goal_type=goal.goal_type,
        target_amount=goal.target_amount,
        progress=goal.progress,
        interest_rate=None,  # Goals model doesn't have this field
        interest_rate_period=None  # Goals model doesn't have this field
    ) for goal in goals]

@router.get("/clients/{client_id}/debt-goals", response_model=List[DebtGoalReturn])
async def get_client_debt_goals(
    client_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get client's debt goals"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Get client's debt goals
    result = await db.execute(
        select(debtrepaymentgoal).where(debtrepaymentgoal.user_id == client_id)
    )
    debt_goals = result.scalars().all()
    
    return [DebtGoalReturn(
        debt_name=debt_goal.goal_name,  # Use goal_name instead of debt_name
        target_amount=debt_goal.target_amount,
        progress=debt_goal.progress,
        interest_rate=debt_goal.interest_rate,
        payment_frequency=debt_goal.interest_type  # Map interest_type to payment_frequency
    ) for debt_goal in debt_goals]

@router.get("/clients/{client_id}/budgets", response_model=List[BudgetReturn])
async def get_client_budgets(
    client_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get client's budgets"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Get client's budgets
    result = await db.execute(
        select(Budgets).where(Budgets.user_id == client_id)
    )
    budgets = result.scalars().all()
    
    return [BudgetReturn(
        budget_id=budget.id,  # Use id instead of budget_id
        budget=budget.budget,
        income=None  # Budgets model doesn't have income field
    ) for budget in budgets]

@router.get("/clients/{client_id}/transactions")
async def get_client_transactions(
    client_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get client's transactions"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Get client's firebase_uid for transaction lookup
    client_result = await db.execute(
        select(User).where(User.id == client_id)
    )
    client_user = client_result.scalars().first()
    
    if not client_user:
        raise HTTPException(status_code=404, detail="Client not found")
    
    # Use the same caching logic as the regular transactions endpoint
    import Cache as cache
    
    try:
        # First check if we have cached transactions for this client
        transactions = await cache.get_cached_transactions(client_user.firebase_uid)
        if transactions:
            return transactions
        else:
            # If no cached data, load and cache it (same as /user/me/transactions/mock)
            from frivolous import frivolous_classifier as fc
            import json
            
            # Load the mock transaction data
            with open("testing_data/transactions/transaction_data.json", "r") as f:
                transaction_data = json.load(f)
            
            # Apply frivolous classification if needed
            classified_data = fc.classify(transaction_data)
            
            # Cache the processed data
            cached_result = {
                "added": classified_data.get("added", []),
                "modified": classified_data.get("modified", []),
                "removed": classified_data.get("removed", [])
            }
            await cache.set_cached_transactions(client_user.firebase_uid, cached_result)
            
            return cached_result
    except Exception as e:
        # Fallback to empty transactions if service fails
        return {"added": []}

@router.get("/clients/{client_id}/notes")
async def get_client_notes(
    client_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get advisor notes for a client"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # For now, return empty notes - you might want to create a separate table for advisor notes
    return {"notes": ""}

@router.put("/clients/{client_id}/notes")
async def update_client_notes(
    client_id: int,
    notes_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Update advisor notes for a client"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # For now, just return success - you might want to create a separate table for advisor notes
    notes = notes_data.get("notes", "")
    return {"message": "Notes updated successfully", "notes": notes}

# Create goals/budgets for clients (POST endpoints)
@router.post("/clients/{client_id}/goals")
async def create_client_goal(
    client_id: int,
    goal_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Create a goal for a client"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Create new goal for client
    new_goal = Goals(
        user_id=client_id,
        goal_name=goal_data.get("goal_name"),
        goal_type=goal_data.get("goal_type"),
        target_amount=goal_data.get("target_amount"),
        progress=goal_data.get("progress", 0)
        # Note: Goals model doesn't have interest_rate or interest_rate_period fields
    )
    
    db.add(new_goal)
    await db.commit()
    await db.refresh(new_goal)
    
    return {"message": "Goal created successfully for client", "goal_name": new_goal.goal_name}

@router.post("/clients/{client_id}/debt-goals")
async def create_client_debt_goal(
    client_id: int,
    debt_goal_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Create a debt goal for a client"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Create new debt goal for client
    new_debt_goal = debtrepaymentgoal(
        user_id=client_id,
        goal_name=debt_goal_data.get("goal_name"),
        target_amount=debt_goal_data.get("target_amount"),
        progress=debt_goal_data.get("progress", 0),
        interest_rate=debt_goal_data.get("interest_rate"),
        interest_type=debt_goal_data.get("payment_frequency", "monthly"),  # Map to interest_type
        start_date=None,  # Set to None for now
        end_date=None    # Set to None for now
    )
    
    db.add(new_debt_goal)
    await db.commit()
    await db.refresh(new_debt_goal)
    
    return {"message": "Debt goal created successfully for client", "debt_name": new_debt_goal.goal_name}

@router.post("/clients/{client_id}/budgets")
async def create_client_budget(
    client_id: int,
    budget_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Create a budget for a client"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    await verify_advisor_client_relationship(user_id, client_id, db)
    
    # Create new budget for client
    new_budget = Budgets(
        user_id=client_id,
        budget=budget_data.get("budget")  # Remove income as it's not in the model
    )
    
    db.add(new_budget)
    await db.commit()
    await db.refresh(new_budget)
    
    return {"message": "Budget created successfully for client", "budget_id": new_budget.id}

