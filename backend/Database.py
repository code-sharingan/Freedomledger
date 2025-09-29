from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
import os
from dotenv import load_dotenv


load_dotenv(dotenv_path=".env.local", override=True)

DATABASE_URL = os.getenv("DATABASE_URL")

engine = create_async_engine(DATABASE_URL, echo=False)  # Set to False for production to avoid logging sensitive data

AsyncSessionLocal = sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)



async def get_db():
    async with AsyncSessionLocal() as session:
        yield session

