# app/models/database.py
from sqlalchemy import (
    Column, Integer, String, Float, DateTime, Boolean,
    Text, ForeignKey, JSON, create_engine
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from datetime import datetime
import os

Base = declarative_base()

engine = None
SessionLocal = None


class User(Base):
    __tablename__ = "users"
    id             = Column(Integer, primary_key=True, index=True)
    platform_id    = Column(String(100), unique=True, index=True)
    name           = Column(String(100), nullable=True)
    currency       = Column(String(10), default="INR")
    monthly_budget = Column(Float, default=0.0)
    news_topics    = Column(String(500), default="")   # comma-separated user topics
    digest_hour    = Column(Integer, default=8)         # daily digest hour
    digest_enabled     = Column(Boolean, default=False)
    last_digest_sent   = Column(DateTime, nullable=True)    # IST naive
    created_at         = Column(DateTime, default=datetime.utcnow)

    expenses       = relationship("Expense",     back_populates="user")
    price_alerts   = relationship("PriceAlert",  back_populates="user")
    chat_history   = relationship("ChatHistory", back_populates="user")
    reminders      = relationship("Reminder",    back_populates="user")
    splits         = relationship("ExpenseSplit", back_populates="user")


class Expense(Base):
    __tablename__ = "expenses"
    id           = Column(Integer, primary_key=True, index=True)
    user_id      = Column(Integer, ForeignKey("users.id"))
    amount       = Column(Float, nullable=False)
    currency     = Column(String(10), default="INR")
    category     = Column(String(50))
    description  = Column(Text)
    created_at   = Column(DateTime, default=datetime.utcnow)
    expense_date = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="expenses")


class PriceAlert(Base):
    __tablename__ = "price_alerts"
    id             = Column(Integer, primary_key=True, index=True)
    user_id        = Column(Integer, ForeignKey("users.id"))
    product_name   = Column(String(200))
    product_url    = Column(Text, nullable=True)
    target_price   = Column(Float, nullable=True)
    use_weekly_low = Column(Boolean, default=False)
    current_price  = Column(Float, nullable=True)
    price_history  = Column(JSON, default=list)
    is_active      = Column(Boolean, default=True)
    created_at     = Column(DateTime, default=datetime.utcnow)
    last_checked   = Column(DateTime, nullable=True)
    user = relationship("User", back_populates="price_alerts")


class ChatHistory(Base):
    __tablename__ = "chat_history"
    id         = Column(Integer, primary_key=True, index=True)
    user_id    = Column(Integer, ForeignKey("users.id"))
    role       = Column(String(20))
    content    = Column(Text)
    intent     = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="chat_history")


class Reminder(Base):
    """Calendar reminders — fire once at a specific datetime."""
    __tablename__ = "reminders"
    id          = Column(Integer, primary_key=True, index=True)
    user_id     = Column(Integer, ForeignKey("users.id"))
    message     = Column(Text)
    remind_at   = Column(DateTime, nullable=False)
    is_sent     = Column(Boolean, default=False)
    created_at  = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="reminders")


class ExpenseSplit(Base):
    """Split expense tracker."""
    __tablename__ = "expense_splits"
    id          = Column(Integer, primary_key=True, index=True)
    user_id     = Column(Integer, ForeignKey("users.id"))
    description = Column(Text)
    total       = Column(Float)
    per_person  = Column(Float)
    num_people  = Column(Integer)
    people      = Column(JSON, default=list)   # [{"name": "Alice", "paid": False}]
    created_at  = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="splits")


def init_db(database_url: str):
    global engine, SessionLocal
    os.makedirs("data", exist_ok=True)
    engine = create_engine(database_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return engine, SessionLocal
