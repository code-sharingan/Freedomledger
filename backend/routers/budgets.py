from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Dict
import aiohttp
from Database import get_db
from Models import User, Goals, Budgets, debtrepaymentgoal, PreferredBudgetVis, PlaidTokens
from schemas import BudgetInput, VisInput
from auth import get_current_user_firebase_uid
from user_helpers import get_user_id_from_firebase_uid, get_or_create_user_from_firebase_uid, get_user_only
from generate_budget_template import BudgetTemplateGenerator
from services.transaction_service import load_user_transactions, calculate_average_monthly_income
from plaid_client import client
from plaid.model.item_remove_request import ItemRemoveRequest
from token_encryption import encrypt_plaid_token, decrypt_plaid_token, is_token_encrypted

router = APIRouter(tags=["budgets"])

@router.post("/user/me/budgets")
async def create_or_update_budget(
    budget: BudgetInput,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Check if budget data contains an ID for updating existing budget
    budget_id = budget.budget_data.get('id')
    
    if budget_id:
        # Update existing budget
        result = await db.execute(
            select(Budgets).where(
                Budgets.id == budget_id, 
                Budgets.user_id == user_id
            )
        )
        existing_budget = result.scalar_one_or_none()
        
        if not existing_budget:
            raise HTTPException(status_code=404, detail="Budget not found")
        
        # Remove ID from budget data before storing (ID is handled by database)
        budget_data_without_id = {k: v for k, v in budget.budget_data.items() if k != 'id'}
        existing_budget.budget = budget_data_without_id
        
        await db.commit()
        await db.refresh(existing_budget)
        return existing_budget
    else:
        # Create new budget
        new_budget = Budgets(user_id=user_id, budget=budget.budget_data)
        db.add(new_budget)
        await db.commit()
        await db.refresh(new_budget)
        return new_budget



@router.get("/user/me/budgets")
async def get_budgets(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    res = await db.execute(select(Budgets).filter(Budgets.user_id == user_id))
    budgets = res.scalars().all()
    return budgets



@router.get("/user/me/budget_templates", response_model=List[Dict])
async def get_budget_templates(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Get goals directly from database
    savings_result = await db.execute(select(Goals).filter(Goals.user_id == user_id))
    savings_goals_db = savings_result.scalars().all()
    savings_goals = [
        {
            "goal_name": goal.goal_name,
            "goal_type": goal.goal_type,
            "target_amount": float(goal.target_amount),
            "progress": float(goal.progress)
        }
        for goal in savings_goals_db
    ]
    
    debt_result = await db.execute(select(debtrepaymentgoal).filter(debtrepaymentgoal.user_id == user_id))
    debt_goals_db = debt_result.scalars().all()
    debt_goals = [
        {
            "goal_name": goal.goal_name,
            "goal_type": "debt_free",
            "target_amount": float(goal.target_amount),
            "progress": float(goal.progress),
            "interest_rate": float(goal.interest_rate),
            "interest_type": goal.interest_type
        }
        for goal in debt_goals_db
    ]

    # Combine goals
    all_goals = savings_goals + debt_goals

    if not all_goals:
        return []

    # Load spending data
    spending_data = await load_user_transactions(firebase_uid, db)
    
    # Generate all budget templates at once
    generator = BudgetTemplateGenerator(spending_data)
    budget_templates = await generator.generate_budget_templates(all_goals)
    
    # Add user_id to each template
    for template in budget_templates:
        template["user_id"] = user_id
    
    return budget_templates

@router.get("/user/me/spending_insights", response_model=Dict)
async def get_spending_insights(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get personalized spending insights for the authenticated user"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)

    # Load spending data
    spending_data = await load_user_transactions(firebase_uid, db)
    
    generator = BudgetTemplateGenerator(spending_data)
    insights = generator.generate_spending_insights()
    
    return insights

@router.post("/user/me/budget_templates/apply")
async def apply_budget_template(
    template_data: Dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Apply a selected budget template as the user's active budget"""
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    # Extract budget data from template
    budget = {
        "income": template_data["income"],
        "goal_name": template_data["goal_name"],
        "monthly_contribution": template_data["monthly_goal_contribution"],
        "fixed_costs": [
            {"name": cost["name"], "limit": float(cost["limit"])}
            for cost in template_data["fixed_costs"]
        ],
        "variable_expenses": [
            {"name": expense["name"], "limit": float(expense["limit"])}
            for expense in template_data["variable_expenses"]
        ],
        "timeline": template_data["timeline"],
        "duration_months": template_data["duration_months"]
    }
    
    # Delete existing budgets
    existing_budgets = await db.execute(
        select(Budgets).where(Budgets.user_id == user_id)
    )
    for budget_to_delete in existing_budgets.scalars().all():
        await db.delete(budget_to_delete)
    
    # Create new budget
    new_budget = Budgets(user_id=user_id, budget=budget)
    db.add(new_budget)
    await db.commit()
    await db.refresh(new_budget)
    
    return {"message": "Budget template applied successfully", "budget_id": new_budget.budget}

@router.delete("/user/me/budgets")
async def delete_budget(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    result = await db.execute(
        select(Budgets).where(Budgets.user_id == user_id)
    )
    budgets_to_delete = result.scalars().all()
    if not budgets_to_delete:
        raise HTTPException(status_code=404, detail="No budgets found for user")

    for budget in budgets_to_delete:
        await db.delete(budget)
        
    await db.commit()
    return {"message": "Budgets deleted successfully"}



@router.get("/user/me/autopopulate-budget-data")
async def autopopulate_budget_data(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    # Load real Plaid transaction data for user
    SPENDING_DATA = await load_user_transactions(firebase_uid, db)
    generator = BudgetTemplateGenerator(SPENDING_DATA)
    user_financial_data = generator._categorize_transactions(transactions=SPENDING_DATA["added"])

    # Calculate average monthly income from last 3 months of actual income transactions
    income = await calculate_average_monthly_income(firebase_uid, db)
    fixed_costs = user_financial_data["fixed_costs"]

    fixed_costs_formatted = [
        {
            "name": list(cost.keys())[0].replace("_", " ").title(),
            "limit": str(list(cost.values())[0])
        } for cost in fixed_costs
    ]

    return {
        "income": income,
        "fixed_costs": fixed_costs_formatted
    }

@router.post("/user/me/preferred_vis", response_model=VisInput)
async def add_preferred_vis(
    vis_data: VisInput,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    new_preference = PreferredBudgetVis(user_id=user_id, vis_id=vis_data.vis_id)
    
    db.add(new_preference)
    await db.commit()
    await db.refresh(new_preference)
    
    return new_preference

@router.get("/user/me/preferred_vis", response_model=List[int])
async def get_preferred_vis(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    query = select(PreferredBudgetVis.vis_id).where(PreferredBudgetVis.user_id == user_id)
    result = await db.execute(query)
    
    vis_ids = result.scalars().all()
    
    return vis_ids

@router.delete("/user/me/preferred_vis/{vis_id}")
async def delete_preferred_vis(
    vis_id: int,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    user_id = await get_user_id_from_firebase_uid(firebase_uid, db)
    
    query = select(PreferredBudgetVis).filter_by(user_id=user_id, vis_id=vis_id)
    result = await db.execute(query)
    preference_to_delete = result.scalar_one_or_none()
    
    if not preference_to_delete:
        raise HTTPException(status_code=404, detail="Preferred visualization not found.")
        
    await db.delete(preference_to_delete)
    await db.commit()
    
    return {"message": "Preferred visualization deleted successfully."}

# TEMPORARY: Plaid token endpoints added here as workaround for routing issue
@router.get("/users/me/alltokens")
async def get_all_plaid_tokens(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all Plaid tokens for the user (temporary location)"""
    user = await get_user_only(firebase_uid, db)
    if user == 0:
        raise HTTPException(status_code=404, detail="User does not exist")        
    tokens = await db.execute(select(PlaidTokens).where(PlaidTokens.firebase_uid == firebase_uid))
    tokens = tokens.scalars().all()
    return tokens

@router.post("/users/me/plaid-tokens")
async def add_plaid_token(
    token_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Add a new Plaid token to the user's account (temporary location)"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        
        # Extract access token from request data
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="access_token is required")
        
        # Encrypt the token before storing
        encrypted_token = encrypt_plaid_token(access_token)

        # Check if this token already exists (compare with encrypted version)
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
        
        # Also update the User table for backward compatibility (keep the latest encrypted token)
        user.access_token = encrypted_token
        
        await db.commit()
        await db.refresh(new_token)
        
        return {"message": "Plaid token successfully added", "access_token": access_token}
        
    except Exception as e:
        await db.rollback()
        print(f"Error adding Plaid token: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error adding Plaid token: {str(e)}")

@router.delete("/users/me/plaid-tokens")
async def delete_plaid_token(
    token_data: dict,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Delete a specific Plaid token (temporary location)"""
    try:
        # Extract token from request data
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="access_token is required")
            
        # Find the token (need to check both encrypted and unencrypted versions for backwards compatibility)
        encrypted_token = encrypt_plaid_token(access_token)
        token_result = await db.execute(
            select(PlaidTokens).where(
                PlaidTokens.firebase_uid == firebase_uid,
                (PlaidTokens.token == access_token) | (PlaidTokens.token == encrypted_token)
            )
        )
        token_obj = token_result.scalars().first()
        
        if not token_obj:
            raise HTTPException(status_code=404, detail="Token not found")
        
        # Remove the item from Plaid (decrypt token if needed)
        try:
            # Decrypt token for Plaid API call
            decrypted_token = decrypt_plaid_token(token_obj.token)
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