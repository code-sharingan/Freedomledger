from sqlalchemy import Column, Integer, String,Numeric,ForeignKey,JSON, Date, PrimaryKeyConstraint, DateTime ,BigInteger, CheckConstraint, UniqueConstraint 
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func
from typing import Text
Base = declarative_base()

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    firebase_uid = Column(String, unique=True, nullable=False, index=True)  # NOT NULL as set in database
    firstname = Column(String, nullable=False)
    lastname = Column(String, nullable=False)
    access_token = Column(String, nullable=False)
    
    # Relationships
    sent_invitations = relationship("UserInvitation", foreign_keys="UserInvitation.sender_id", cascade="all, delete-orphan")
    received_invitations = relationship("UserInvitation", foreign_keys="UserInvitation.client_id", cascade="all, delete-orphan")
    


class Goals(Base):
    __tablename__ = "goals"
    goal_id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer,ForeignKey("users.id")) 
    goal_name=Column(String,index=True,nullable=False)
    goal_type=Column(String,nullable=False)
    target_amount=Column(Numeric(12,2),nullable=False)
    progress = Column(Numeric(12,2),default=0.00)

    
class Budgets(Base):
    __tablename__ = "budgets"
    id = Column(Integer,primary_key=True,index=True)
    user_id = Column(Integer,ForeignKey("users.id", ondelete="CASCADE"),nullable=False)
    budget =Column(JSONB,nullable=False)


class debtrepaymentgoal(Base):
    __tablename__ = "debtrepaymentgoal"
    id = Column(Integer,primary_key=True,index=True)
    user_id = Column(Integer,ForeignKey("users.id", ondelete="CASCADE"),nullable=False)
    goal_name=Column(String,index=True,nullable=False)
    target_amount=Column(Numeric(12,2),nullable=False)
    progress = Column(Numeric(12,2),default=0.00)
    interest_rate=Column(Numeric(12,2),nullable=False)
    interest_type = Column(String,nullable=False)
    start_date = Column(Date)
    end_date = Column(Date) 

class PreferredBudgetVis(Base):
    __tablename__ = "preferredbudgetvis"
    
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    vis_id = Column(Integer, nullable=False)
    
    __table_args__ = (
        PrimaryKeyConstraint('user_id', 'vis_id'),
    )
class Advisor(Base):
    __tablename__ = "advisors"
    
    advisor_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    
    # Relationship to user table
    user = relationship("User", foreign_keys=[advisor_id])

class Client(Base):
    __tablename__ = "clients"
    
    client_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    advisor_id = Column(Integer, ForeignKey("advisors.advisor_id", ondelete="SET NULL"), nullable=True)
    
    # Relationships
    user = relationship("User", foreign_keys=[client_id])
    advisor = relationship("Advisor", foreign_keys=[advisor_id])

class Groups(Base):
    __tablename__ = "groups"

    group_id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    group_name = Column(String(255), nullable=False)
    date_created = Column(DateTime(timezone=False), server_default=func.now())

    # Relationships
    owner = relationship("User", backref="owned_groups")
    members = relationship(
        "GrpMembers",
        back_populates="group",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

class GrpMembers(Base):
    __tablename__ = "grpmembers"

    group_id = Column(Integer, ForeignKey("groups.group_id", ondelete="CASCADE"), primary_key=True, nullable=False)
    user_id  = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False)

    # Relationships
    group = relationship("Groups", back_populates="members")
    user  = relationship("User", backref="group_memberships")


class PlaidTokens(Base):
    __tablename__ = "plaidtokens"

    firebase_uid = Column(String, primary_key=True, nullable=False)
    token = Column(String, primary_key=True, nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint('firebase_uid', 'token'),
    )

class UserInvitation(Base):
    __tablename__ = 'user_invitations'

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    sender_id = Column(Integer, ForeignKey('users.id', ondelete="CASCADE"), nullable=False)
    client_id = Column(Integer, ForeignKey('users.id', ondelete="CASCADE"), nullable=False)
    invitation_type = Column(String, nullable=False)
    invitation_status = Column(String, nullable=False, server_default='pending')
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    sender = relationship("User", foreign_keys=[sender_id])
    client = relationship("User", foreign_keys=[client_id])

    __table_args__ = (
        CheckConstraint("sender_id != client_id", name="ck_not_self"),
        CheckConstraint("invitation_status IN ('pending', 'accepted', 'rejected')", 
                       name="user_invitations_invitation_status_check"),
        CheckConstraint("invitation_type IN ('advisor_client', 'group')", 
                       name="user_invitations_invitation_type_check"),
    )


class Conversations(Base):
    __tablename__ = "conversations"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    kind = Column(String, nullable=False)
    group_id = Column(Integer, ForeignKey("groups.group_id", ondelete="CASCADE"), nullable=True)
    created_at = Column(DateTime(timezone=False), server_default=func.now())
    last_message_at = Column(DateTime(timezone=True))

    participants = relationship(
        "ConversationParticipant",
        back_populates="conversation",
        cascade="all, delete-orphan"
    )
    messages = relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("kind IN ('direct','group')", name="chk_conversation_kind"),
    )

class ConversationParticipant(Base):
    __tablename__ = "conversation_participants"

    conversation_id = Column(
        BigInteger,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False
    )
    user_id = Column(
        String,
        ForeignKey("users.firebase_uid", ondelete="CASCADE"),
        primary_key=True,
        nullable=False
    )
    joined_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    role = Column(String, nullable=False, server_default="member")

    conversation = relationship("Conversations", back_populates="participants")


class Message(Base):
    __tablename__="messages"
    id = Column(BigInteger, primary_key=True, autoincrement=True, nullable=False)
    conversation_id=Column (BigInteger, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    sender_id = Column(String, ForeignKey("users.firebase_uid" , ondelete="Cascade"), nullable=False)
    body = Column(String,nullable=False)
    created_at= Column(DateTime(timezone=True),server_default=func.now(),nullable=False)
    edited_at = Column(DateTime(timezone=True))
    conversation = relationship("Conversations", back_populates="messages")


# discord style invitaions for group models

class GroupInviteLink(Base):
    __tablename__ = "group_invites"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    group_id = Column(Integer, ForeignKey("groups.group_id", ondelete="CASCADE"), nullable=False)
    inviter_id = Column(String(100), ForeignKey("users.firebase_uid", ondelete="CASCADE"), nullable=False)
    code = Column(String, unique=True, nullable=False)
    max_uses = Column(Integer, nullable=True)
    uses = Column(Integer, nullable=False, server_default="0")
    created_at= Column(DateTime(timezone=True),server_default=func.now(),nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    group = relationship("Groups")
    inviter = relationship("User", foreign_keys=[inviter_id])


class GroupSharedAccount(Base):
    __tablename__ = "group_shared_accounts"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    group_id = Column(BigInteger, ForeignKey("groups.group_id", ondelete="CASCADE"), nullable=False)
    added_by = Column(String(100), ForeignKey("users.firebase_uid", ondelete="CASCADE"), nullable=False)
    plaid_token = Column(String(100), nullable=False)
    account_last4 = Column(String(4), nullable=False)

    group = relationship("Groups")
    user = relationship("User", foreign_keys=[added_by])


class GroupBudget(Base):
    __tablename__ = "group_budgets"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    group_id = Column(Integer, ForeignKey("groups.group_id", ondelete="CASCADE"), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    title = Column(String(255), nullable=False)
    budget = Column(JSONB, nullable=False)
    created_at = Column(DateTime(timezone=False), server_default=func.now(), nullable=False)

    # Relationships
    group = relationship("Groups")
    creator = relationship("User", foreign_keys=[created_by])

    __table_args__ = (
        UniqueConstraint('group_id', 'created_by', name='group_budgets_group_id_created_by_key'),
    )
