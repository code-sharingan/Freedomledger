from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from dotenv import load_dotenv
from datetime import datetime, date
from decimal import Decimal
import json
from auth import get_current_user_firebase_uid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from Database import get_db
from Models import PlaidTokens
from user_helpers import get_user_only
from plaid_client import client
from plaid.model.item_remove_request import ItemRemoveRequest

# Import routers
from routers import users, goals, budgets, transactions, debt_goals, liabilities, advisors, clients, groups, conversations, group_invites, group_budgets

# Load environment variables
load_dotenv(dotenv_path=".env.local", override=True)

# Custom JSON encoder for date objects
class CustomJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        elif isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)

# Create FastAPI app with custom JSON encoder
from fastapi.responses import JSONResponse

class CustomJSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(content, cls=CustomJSONEncoder, ensure_ascii=False).encode("utf-8")

app = FastAPI(default_response_class=CustomJSONResponse)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001", "http://localhost:3002", "http://localhost:3003", "http://freedomledger.us-east-1.elasticbeanstalk.com", "https://freedomledger.us-east-1.elasticbeanstalk.com", "http://freedomledger.pro", "https://freedomledger.pro"],  # Multiple ports for dev
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Root endpoint
@app.get("/")
async def root():
    return {"message": "Plaid FastAPI backend is running!"}

# Debug endpoint to test if changes are being loaded
@app.get("/debug-main")
async def debug_main():
    return {"message": "Debug endpoint in main.py working", "timestamp": "2025-01-22-updated"}

# Include routers
app.include_router(users.router)
app.include_router(goals.router)
app.include_router(budgets.router)
app.include_router(transactions.router)
app.include_router(debt_goals.router)
app.include_router(liabilities.router)
app.include_router(advisors.router)
app.include_router(clients.router)
app.include_router(groups.router)
app.include_router(group_invites.router)
app.include_router(group_budgets.router)
app.include_router(conversations.router)


application = app
# Run the application
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "application:application",
        host="127.0.0.1",
        port=8000,
        reload=True,
        log_level="info"
    )