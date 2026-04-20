# app/services/expense_service.py
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.models.database import Expense, User
from app.agents.groq_agent import categorize_expense, generate_response
from loguru import logger
from typing import Optional


def get_or_create_user(db: Session, platform_id: str, name: str = None) -> User:
    user = db.query(User).filter(User.platform_id == platform_id).first()
    if not user:
        user = User(platform_id=platform_id, name=name or "User")
        db.add(user)
        db.commit()
        db.refresh(user)
        logger.info(f"Created new user: {platform_id}")
    elif name and not user.name:
        user.name = name
        db.commit()
    return user


async def add_expense(db: Session, user_id: int, amount: float, description: str,
                      category: str = None, currency: str = "INR") -> dict:
    if not category:
        cat_data = categorize_expense(description, amount)
        category = cat_data.get("category", "Other")
        saving_tip = cat_data.get("saving_tip", "")
    else:
        saving_tip = ""

    expense = Expense(
        user_id=user_id,
        amount=amount,
        currency=currency,
        category=category,
        description=description,
        expense_date=datetime.utcnow(),
    )
    db.add(expense)
    db.commit()
    db.refresh(expense)

    emoji_map = {
        "Food": "🍔", "Transport": "🚗", "Shopping": "🛍️",
        "Healthcare": "💊", "Entertainment": "🎬", "Education": "📚",
        "Utilities": "💡", "Investment": "📈", "Personal": "👤", "Other": "💰",
    }
    emoji = emoji_map.get(category, "💰")
    msg = (
        f"✅ *Expense Recorded!*\n\n"
        f"{emoji} *Category:* {category}\n"
        f"💵 *Amount:* ₹{amount:,.2f}\n"
        f"📝 *Note:* {description}\n"
        f"📅 *Date:* {expense.expense_date.strftime('%d %b %Y')}"
    )
    if saving_tip:
        msg += f"\n\n💡 *Tip:* {saving_tip}"
    return {"expense_id": expense.id, "category": category, "message": msg}


def get_expense_summary(db: Session, user_id: int, days: int = 30) -> dict:
    since = datetime.utcnow() - timedelta(days=days)
    expenses = (
        db.query(Expense)
        .filter(Expense.user_id == user_id, Expense.expense_date >= since)
        .order_by(Expense.expense_date.desc())
        .all()
    )

    total = sum(e.amount for e in expenses)
    by_category = {}
    for e in expenses:
        by_category[e.category] = by_category.get(e.category, 0) + e.amount

    # Daily breakdown
    daily = {}
    for e in expenses:
        day = e.expense_date.strftime("%Y-%m-%d")
        daily[day] = daily.get(day, 0) + e.amount

    return {
        "total": total,
        "count": len(expenses),
        "by_category": dict(sorted(by_category.items(), key=lambda x: -x[1])),
        "daily": daily,
        "expenses": expenses,
        "days": days,
    }


def format_expense_summary(summary: dict, days: int = 30, budget: float = 0) -> str:
    total = summary["total"]
    by_cat = summary["by_category"]
    count = summary["count"]

    if count == 0:
        return f"📊 No expenses recorded in the last {days} days.\n\nStart by telling me: _\"Spent ₹500 on lunch\"_"

    emoji_map = {
        "Food": "🍔", "Transport": "🚗", "Shopping": "🛍️",
        "Healthcare": "💊", "Entertainment": "🎬", "Education": "📚",
        "Utilities": "💡", "Investment": "📈", "Personal": "👤", "Other": "💰",
    }

    lines = [f"📊 *Expense Summary — Last {days} Days*\n"]
    lines.append(f"💵 *Total Spent:* ₹{total:,.2f}")
    lines.append(f"🧾 *Transactions:* {count}\n")

    lines.append("*By Category:*")
    for cat, amt in by_cat.items():
        pct = (amt / total * 100) if total > 0 else 0
        emoji = emoji_map.get(cat, "💰")
        bar = "█" * int(pct / 10)
        lines.append(f"{emoji} {cat}: ₹{amt:,.0f} ({pct:.1f}%) {bar}")

    if budget > 0:
        remaining = budget - total
        pct_used = (total / budget * 100)
        lines.append(f"\n🎯 *Budget:* ₹{budget:,.0f}")
        if remaining >= 0:
            lines.append(f"✅ *Remaining:* ₹{remaining:,.0f} ({100-pct_used:.1f}% left)")
        else:
            lines.append(f"⚠️ *Overspent by:* ₹{abs(remaining):,.0f} ({pct_used:.1f}% used)")

    # Top expense
    if summary["expenses"]:
        top = max(summary["expenses"], key=lambda x: x.amount)
        lines.append(f"\n💸 *Highest Single:* ₹{top.amount:,.0f} — {top.description[:30]}")

    return "\n".join(lines)


def get_weekly_expense_data(db: Session, user_id: int) -> dict:
    """Get expense data for the past 7 days for weekly report."""
    return get_expense_summary(db, user_id, days=7)
