from pydantic import BaseModel ,conint
from typing import Optional, List, Dict, Any
from datetime import date, datetime

class UserCreate(BaseModel):
    firebase_uid: str
    firstname: str
    lastname: str
    access_token: Optional[str] = None  # Plaid access token (optional, stored separately via exchange-token route)

class UserReturn(BaseModel):
    id: int
    firebase_uid: str
    firstname: str
    lastname: str

class GoalReturn(BaseModel):
    goal_name: str
    goal_type: str
    target_amount: float
    progress: Optional[float] = 0.0
    interest_rate: Optional[float] = None
    interest_rate_period: Optional[str] = None

class DebtGoalReturn(BaseModel):
    debt_name: str
    target_amount: float
    progress: float
    interest_rate: Optional[float] = None
    payment_frequency: Optional[str] = None

class BudgetReturn(BaseModel):
    budget_id: int
    budget: dict
    income: Optional[float] = None

class TransactionReturn(BaseModel):
    transaction_id: str
    account_id: str
    amount: float
    date: Optional[str] = None
    name: str
    merchant_name: Optional[str] = None
    category: Optional[list] = None
    personal_finance_category: Optional[dict] = None
class PlaidToken(BaseModel):
    access_token: str


class Goal(BaseModel):
    user_id: Optional[int] = None  # Optional since endpoint gets user_id from auth
    goal_name: str
    goal_type: str
    target_amount: float
    progress: Optional[float] = 0.0


class GoalUpdate(BaseModel):
    goal_name: Optional[str] = None
    target_amount: Optional[float] = None
    progress: Optional[float] = None

class BudgetInput(BaseModel):
    user_id: Optional[int] = None  # Optional since endpoint gets user_id from auth
    budget_data: dict


class DebtGoal(BaseModel):
    user_id: Optional[int] = None  # Optional since endpoint gets user_id from auth
    goal_name: str 
    target_amount: float
    progress: float
    interest_rate: float
    interest_type: str
    start_date: date
    end_date:date

class DebtGoalReply(BaseModel):
    debt: DebtGoal

class VisInput(BaseModel):
    vis_id: int

# Advisor schemas
class AdvisorReturn(BaseModel):
    advisor_id: int
    firstname: str
    lastname: str

class ClientReturn(BaseModel):
    client_id: int
    firstname: str
    lastname: str
    advisor_id: Optional[int] = None

class ClientIDList(BaseModel):
    client_ids: list[int]

# Group schemas
class GroupCreate(BaseModel):
    owner_id: int 
    group_name: str 

class GroupUpdate(BaseModel):
    group_name: str

class GroupOut(BaseModel):
    group_id: int
    owner_id: int
    group_name: str
    date_created: Optional[datetime] = None

class MemberAdd(BaseModel):
    user_id: int 
    group_id: int

class MemberOut(BaseModel):
    user_id: int
    group_id: int

# Updated invitation schemas for new structure
class InvitationCreate(BaseModel):
    client_email: str  # Email to find the client
    invitation_type: str = "advisor_client"

class InvitationCreateById(BaseModel):
    client_id: int  # User ID of the client
    invitation_type: str = "advisor_client"

class InvitationUpdate(BaseModel):
    invitation_status: str  # 'accepted' or 'rejected'

class InvitationOut(BaseModel):
    id: int
    sender_id: int
    client_id: int
    sender_name: str  # Will be populated from join
    client_name: str  # Will be populated from join
    invitation_type: str
    invitation_status: str
    created_at: datetime

    class Config:
        from_attributes = True

class InvitationList(BaseModel):
    invitations: List[InvitationOut]

class UserSearchResult(BaseModel):
    id: int
    firstname: str
    lastname: str
    firebase_uid: str

    
class InviteLinkCreate(BaseModel):
    expires_in_hours: Optional[conint(gt=0, le=24*365)] = 72   # default 3 days
    max_uses: Optional[conint(gt=0, le=1000)] = 1              # default single-use

class InviteLinkOut(BaseModel):
    id: int
    group_id: int
    inviter_id: str  # Changed to str to match firebase_uid
    code: str
    max_uses: Optional[int]
    uses: int
    created_at: datetime
    expires_at: Optional[datetime]

# Group Invitation schemas for no-schema-change approach
class SharedAccount(BaseModel):
    plaid_account_id: str
    account_name: str
    account_type: str
    institution_name: Optional[str] = None

class GroupInviteWithAccounts(BaseModel):
    client_user_id: int
    shared_accounts: List[SharedAccount] = []
    message: Optional[str] = None

class GroupInvitePreview(BaseModel):
    group_id: int
    group_name: str
    inviter_name: str
    shared_accounts: List[SharedAccount]
    shared_accounts_count: int
    expires_at: Optional[datetime] = None

class SharedAccountsUpdate(BaseModel):
    shared_accounts: List[SharedAccount]

class GroupSharedAccountsResponse(BaseModel):
    group_id: int
    shared_accounts: List[Dict[str, Any]]
    total_count: int

class GroupSharedAccountCreate(BaseModel):
    plaid_account_id: str

class GroupSharedAccountOut(BaseModel):
    id: int
    group_id: int
    added_by: str
    account_details: dict  # Rich account information instead of raw token

    class Config:
        from_attributes = True


# Group Budget schemas
class GroupBudgetCreate(BaseModel):
    group_id: int
    title: str
    budget: Dict[str, Any]

class GroupBudgetUpdate(BaseModel):
    title: Optional[str] = None
    budget: Optional[Dict[str, Any]] = None

class GroupBudgetOut(BaseModel):
    id: int
    group_id: int
    created_by: Optional[int] = None
    title: str
    budget: Dict[str, Any]
    created_at: datetime

    class Config:
        from_attributes = True

