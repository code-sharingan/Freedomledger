from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from plaid.model.liabilities_get_request import LiabilitiesGetRequest
from plaid.model.accounts_get_request import AccountsGetRequest
from Database import get_db
from auth import get_current_user_firebase_uid
from user_helpers import get_or_create_user_from_firebase_uid
from plaid_client import client
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from datetime import datetime, date
import calendar
from Models import debtrepaymentgoal as DebtGoal  # Import your existing DebtGoal model
from schemas import DebtGoal as DebtGoalSchema  # Import the Pydantic schema

router = APIRouter(prefix="/liabilities", tags=["liabilities"])

@router.get("/debug/test-liability-data")
async def test_liability_data(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Debug endpoint to test if liability data is available for the user's linked account"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        
        if not user.access_token:
            return {"error": "User has not linked their bank account"}

        # Get accounts first to see what's connected
        accounts_request = AccountsGetRequest(access_token=user.access_token)
        accounts_response = client.accounts_get(accounts_request)
        accounts_data = accounts_response.to_dict()
        
        # Try to get liabilities data
        liabilities_request = LiabilitiesGetRequest(access_token=user.access_token)
        liabilities_response = client.liabilities_get(liabilities_request)
        liabilities_data = liabilities_response.to_dict()
        
        return {
            "user_id": firebase_uid,
            "access_token_preview": "hidden",  # Token hidden for security
            "accounts_count": len(accounts_data.get('accounts', [])),
            "accounts": [
                {
                    "name": acc.get('name'),
                    "type": acc.get('type'),
                    "subtype": acc.get('subtype'),
                    "account_id": acc.get('account_id')[:8] + "..."
                } for acc in accounts_data.get('accounts', [])
            ],
            "has_liabilities_key": bool(liabilities_data.get('liabilities')),
            "liabilities_summary": {
                "credit_cards": len(liabilities_data.get('liabilities', {}).get('credit', [])),
                "student_loans": len(liabilities_data.get('liabilities', {}).get('student', [])),
                "mortgages": len(liabilities_data.get('liabilities', {}).get('mortgage', []))
            } if liabilities_data.get('liabilities') else None,
            "raw_liabilities_keys": list(liabilities_data.keys()),
            "institution_recommendation": "For liability data in Plaid sandbox, try connecting to 'First Platypus Bank' with username 'user_good' and password 'pass_good'"
        }
        
    except Exception as e:
        return {"error": f"Debug test failed: {str(e)}"}


class SuggestedDebtGoal(BaseModel):
    """Suggested debt goal from Plaid liabilities - matches DebtGoal schema"""
    goal_name: str
    target_amount: float
    progress: float = 0.0
    interest_rate: float
    interest_type: str = "monthly"  # Compounding frequency: "monthly" or "yearly"
    start_date: date
    end_date: date
    # Additional metadata for the UI (not saved to DB)
    account_id: str
    account_name: str
    minimum_payment: float
    current_balance: float
    debt_type: str  # "credit", "student", "mortgage"

class LiabilityAccount(BaseModel):
    account_id: str
    account_name: str
    account_type: str
    account_subtype: str
    current_balance: float
    available_balance: Optional[float] = None  # Can be None
    liability_details: Dict[str, Any]

@router.get("/accounts")
async def get_liability_accounts(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Get all liability accounts (credit cards, loans, mortgages) for a user"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        
        if not user.access_token:
            print(f"User {firebase_uid} has no access token")
            raise HTTPException(status_code=400, detail="User has not linked their bank account")

        print(f"Using access token (hidden) for liability data")
        
        # Get accounts first
        accounts_request = AccountsGetRequest(access_token=user.access_token)
        accounts_response = client.accounts_get(accounts_request)
        
        # Get liabilities data
        liabilities_request = LiabilitiesGetRequest(access_token=user.access_token)
        liabilities_response = client.liabilities_get(liabilities_request)
        
        # Convert responses to dict format for easier processing
        accounts_data = accounts_response.to_dict()
        liabilities_data = liabilities_response.to_dict()
        
        print(f"Accounts API call successful, got {len(accounts_data.get('accounts', []))} accounts")
        print("Liabilities API call successful")
        
        print("Liabilities data structure:")
        print(f"  - Has 'liabilities' key: {bool(liabilities_data.get('liabilities'))}")
        if liabilities_data.get('liabilities'):
            liab = liabilities_data['liabilities']
            print(f"  - Credit cards: {len(liab.get('credit', []))}")
            print(f"  - Student loans: {len(liab.get('student', []))}")
            print(f"  - Mortgages: {len(liab.get('mortgage', []))}")
        else:
            print("  - No liabilities data returned from Plaid API")
        
        liability_accounts = []
        
        # Check if liabilities data exists at all
        if not liabilities_data.get('liabilities'):
            print("No liabilities key found in Plaid response, returning empty list")
            return liability_accounts
        
        # Process credit card liabilities
        if liabilities_data['liabilities'].get('credit'):
            for credit_liability in liabilities_data['liabilities']['credit']:
                # Find matching account
                account = next((acc for acc in accounts_data['accounts'] 
                              if acc['account_id'] == credit_liability['account_id']), None)
                
                if account:
                    liability_accounts.append(LiabilityAccount(
                        account_id=account['account_id'],
                        account_name=account['name'],
                        account_type=account['type'],  # Now it's a string from to_dict()
                        account_subtype=account['subtype'] or '',  # Handle None subtype
                        current_balance=abs(account['balances']['current']),  # Make positive for debt
                        available_balance=account['balances'].get('available'),  # Can be None
                        liability_details={
                            'type': 'credit',
                            'minimum_payment': credit_liability.get('minimum_payment_amount', 0),
                            'next_payment_due_date': credit_liability.get('next_payment_due_date'),
                            'last_payment_amount': credit_liability.get('last_payment_amount', 0),
                            'last_statement_balance': credit_liability.get('last_statement_balance', 0),
                            'is_overdue': credit_liability.get('is_overdue', False),
                            'aprs': credit_liability.get('aprs', [])
                        }
                    ))
        
        # Process student loan liabilities
        if liabilities_data['liabilities'].get('student'):
            for student_liability in liabilities_data['liabilities']['student']:
                # Find matching account
                account = next((acc for acc in accounts_data['accounts'] 
                              if acc['account_id'] == student_liability['account_id']), None)
                
                if account:
                    liability_accounts.append(LiabilityAccount(
                        account_id=account['account_id'],
                        account_name=account['name'],
                        account_type=account['type'],  # Now it's a string from to_dict()
                        account_subtype=account['subtype'] or '',  # Handle None subtype
                        current_balance=abs(account['balances']['current']),
                        available_balance=account['balances'].get('available'),  # Can be None
                        liability_details={
                            'type': 'student',
                            'minimum_payment': student_liability.get('minimum_payment_amount', 0),
                            'next_payment_due_date': student_liability.get('next_payment_due_date'),
                            'interest_rate': student_liability.get('interest_rate_percentage', 0),
                            'loan_status': student_liability.get('loan_status', {}),
                            'origination_principal_amount': student_liability.get('origination_principal_amount', 0),
                            'outstanding_interest_amount': student_liability.get('outstanding_interest_amount', 0),
                            'repayment_plan': student_liability.get('repayment_plan', {})
                        }
                    ))
        
        # Process mortgage liabilities
        if liabilities_data['liabilities'].get('mortgage'):
            for mortgage_liability in liabilities_data['liabilities']['mortgage']:
                # Find matching account
                account = next((acc for acc in accounts_data['accounts'] 
                              if acc['account_id'] == mortgage_liability['account_id']), None)
                
                if account:
                    liability_accounts.append(LiabilityAccount(
                        account_id=account['account_id'],
                        account_name=account['name'],
                        account_type=account['type'],  # Now it's a string from to_dict()
                        account_subtype=account['subtype'] or '',  # Handle None subtype
                        current_balance=abs(account['balances']['current']),
                        available_balance=account['balances'].get('available'),  # Can be None
                        liability_details={
                            'type': 'mortgage',
                            'minimum_payment': mortgage_liability.get('next_monthly_payment', 0),
                            'interest_rate': mortgage_liability.get('interest_rate', {}).get('percentage', 0),
                            'loan_term': mortgage_liability.get('loan_term', ''),
                            'maturity_date': mortgage_liability.get('maturity_date'),
                            'origination_principal_amount': mortgage_liability.get('origination_principal_amount', 0),
                            'ytd_interest_paid': mortgage_liability.get('ytd_interest_paid', 0),
                            'ytd_principal_paid': mortgage_liability.get('ytd_principal_paid', 0)
                        }
                    ))
        
        return liability_accounts
        
    except Exception as e:
        print(f"Error fetching liability accounts: {str(e)}")
        print(f"Error type: {type(e).__name__}")
        import traceback
        print(f"Full traceback: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Error fetching liability accounts: {str(e)}")

@router.get("/suggested-debt-goals")
async def get_suggested_debt_goals_from_liabilities(
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
) -> List[SuggestedDebtGoal]:
    """Generate suggested debt goals from user's liabilities that can be converted to DebtGoal objects"""
    try:
        print(f"Fetching liability accounts for user: {firebase_uid}")
        liability_accounts = await get_liability_accounts(firebase_uid, db)
        print(f"Found {len(liability_accounts)} liability accounts")
        for account in liability_accounts:
            print(f"  - {account.account_name}: ${account.current_balance} ({account.liability_details['type']})")
        
        suggested_goals = []
        
        # If no liability accounts found, return empty list gracefully
        if not liability_accounts:
            print("No liability accounts found, returning empty goals list")
            return suggested_goals
        
        for account in liability_accounts:
            if account.current_balance <= 0:
                continue  # Skip accounts with no debt
                
            liability_details = account.liability_details
            
            # Determine interest rate and compounding frequency
            interest_rate = 0.0
            interest_type = "monthly"  # Most debt compounds monthly
            
            if liability_details['type'] == 'credit':
                # Credit cards compound monthly
                interest_type = "monthly"
                # Use purchase APR if available
                aprs = liability_details.get('aprs', [])
                purchase_apr = next((apr for apr in aprs if apr['apr_type'] == 'purchase_apr'), None)
                if purchase_apr:
                    interest_rate = purchase_apr['apr_percentage']
                else:
                    # Use first available APR
                    if aprs:
                        interest_rate = aprs[0]['apr_percentage']
            elif liability_details['type'] == 'student':
                # Student loans typically compound monthly
                interest_type = "monthly"
                interest_rate = liability_details.get('interest_rate', 0)
            elif liability_details['type'] == 'mortgage':
                # Mortgages typically compound monthly
                interest_type = "monthly"
                interest_rate = liability_details.get('interest_rate', 0)
            
            # Calculate a reasonable end date (2 years from now as default)
            start_date = date.today()
            end_date = add_months(start_date, 24)  # Default 2 year payoff
            
            # Create goal name
            goal_name = f"Pay off {account.account_name}"
            if liability_details['type'] == 'credit':
                goal_name = f"Pay off {account.account_name} Credit Card"
            elif liability_details['type'] == 'student':
                goal_name = f"Pay off {account.account_name} Student Loan"
            elif liability_details['type'] == 'mortgage':
                goal_name = f"Pay off {account.account_name} Mortgage"
            
            suggested_goal = SuggestedDebtGoal(
                goal_name=goal_name,
                target_amount=account.current_balance,
                progress=0.0,
                interest_rate=interest_rate,
                interest_type=interest_type,
                start_date=start_date,
                end_date=end_date,
                account_id=account.account_id,
                account_name=account.account_name,
                minimum_payment=liability_details.get('minimum_payment', 0),
                current_balance=account.current_balance,
                debt_type=liability_details['type']
            )
            
            suggested_goals.append(suggested_goal)
        
        return suggested_goals
        
    except Exception as e:
        print(f"Error generating suggested debt goals: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error generating suggested debt goals: {str(e)}")

def add_months(start_date: date, months: int) -> date:
    """Add months to a date"""
    month = start_date.month - 1 + months
    year = start_date.year + month // 12
    month = month % 12 + 1
    day = min(start_date.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)

# Endpoint for onboarding flow - creates DebtGoal objects
class CreateDebtGoalsFromSuggestions(BaseModel):
    selected_goals: List[SuggestedDebtGoal]

@router.post("/create-debt-goals-from-suggestions")
async def create_debt_goals_from_suggestions(
    request: CreateDebtGoalsFromSuggestions,
    firebase_uid: str = Depends(get_current_user_firebase_uid),
    db: AsyncSession = Depends(get_db)
):
    """Create DebtGoal objects from selected suggestions during onboarding"""
    try:
        user = await get_or_create_user_from_firebase_uid(firebase_uid, db)
        created_goals = []
        
        for suggested_goal in request.selected_goals:
            # Create DebtGoal using your existing model
            debt_goal = DebtGoal(
                user_id=user.id,
                goal_name=suggested_goal.goal_name,
                target_amount=suggested_goal.target_amount,
                progress=suggested_goal.progress,
                interest_rate=suggested_goal.interest_rate,
                interest_type=suggested_goal.interest_type,
                start_date=suggested_goal.start_date,
                end_date=suggested_goal.end_date
            )
            
            db.add(debt_goal)
            created_goals.append(debt_goal)
        
        await db.commit()
        
        # Refresh all created goals to get their IDs
        for goal in created_goals:
            await db.refresh(goal)
        
        return {
            "message": f"Successfully created {len(created_goals)} debt goals",
            "goals": [
                {
                    "id": goal.id,
                    "goal_name": goal.goal_name,
                    "target_amount": goal.target_amount,
                    "progress": goal.progress,
                    "interest_rate": goal.interest_rate,
                    "start_date": goal.start_date.isoformat(),
                    "end_date": goal.end_date.isoformat()
                } for goal in created_goals
            ]
        }
        
    except Exception as e:
        await db.rollback()
        print(f"Error creating debt goals from suggestions: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error creating debt goals: {str(e)}")