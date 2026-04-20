# app/services/report_service.py
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from app.models.database import Expense, PriceAlert, ChatHistory, User
from app.agents.groq_agent import summarize_for_weekly_report
from app.services.expense_service import get_expense_summary, format_expense_summary
from loguru import logger
import json


def generate_weekly_report(db: Session, user_id: int, user_name: str = "User") -> list[dict]:
    """
    Returns a list of {service, message} dicts — one per service.
    Each will be sent as a separate Telegram message.
    """
    since = datetime.utcnow() - timedelta(days=7)
    reports = []

    # ── 1. EXPENSE REPORT ─────────────────────────────────
    try:
        summary = get_expense_summary(db, user_id, days=7)
        user = db.query(User).filter(User.id == user_id).first()
        budget = user.monthly_budget if user else 0

        if summary["count"] > 0:
            expense_msg = format_expense_summary(summary, days=7, budget=budget)
            # Add AI analysis
            cat_data = json.dumps(summary["by_category"], indent=2)
            ai_tip = summarize_for_weekly_report("Expense Tracker", f"Total: ₹{summary['total']:.0f} in 7 days\nBy category: {cat_data}")
            expense_msg += f"\n\n🤖 *AI Analysis:*\n{ai_tip}"
        else:
            expense_msg = "💰 *Expense Report — This Week*\n\nNo expenses recorded this week.\n\nStart tracking: _\"Spent ₹500 on lunch\"_"

        reports.append({"service": "💰 Expenses", "message": expense_msg})
    except Exception as e:
        logger.error(f"Expense report error: {e}")

    # ── 2. PRICE ALERTS REPORT ────────────────────────────
    try:
        alerts = (
            db.query(PriceAlert)
            .filter(PriceAlert.user_id == user_id, PriceAlert.is_active == True)
            .all()
        )
        # Filter out junk alerts — product_name must look like an actual product
        # (short, not a question, no "Show me" etc.)
        real_alerts = [
            a for a in alerts
            if a.product_name
            and len(a.product_name) <= 100
            and not any(w in a.product_name.lower() for w in [
                "show me", "what", "how", "tell me", "give me", "price tracker",
                "can do", "service", "use it"
            ])
        ]

        if real_alerts:
            lines = ["🛒 *Price Alerts — This Week*\n"]
            for a in real_alerts:
                current = f"₹{a.current_price:,.0f}" if a.current_price else "Not checked yet"
                target  = f"₹{a.target_price:,.0f}" if a.target_price else "Weekly low"
                last    = a.last_checked.strftime("%d %b") if a.last_checked else "Never"
                lines.append(f"📌 *{a.product_name[:50]}*")
                lines.append(f"   💰 Current: {current} | 🎯 Target: {target}")
                lines.append(f"   🕐 Last checked: {last}\n")
        else:
            lines = ["🛒 *Price Alerts — This Week*\n\nNo active price alerts.\n\nStart tracking: _\"Track iPhone price, alert below ₹70000\"_"]

        reports.append({"service": "🛒 Price Alerts", "message": "\n".join(lines)})
    except Exception as e:
        logger.error(f"Price alerts report error: {e}")

    # ── 3. CHAT ACTIVITY REPORT ───────────────────────────
    try:
        chats = (
            db.query(ChatHistory)
            .filter(ChatHistory.user_id == user_id, ChatHistory.created_at >= since)
            .all()
        )
        if chats:
            intent_counts = {}
            for c in chats:
                if c.intent:
                    intent_counts[c.intent] = intent_counts.get(c.intent, 0) + 1

            sorted_intents = sorted(intent_counts.items(), key=lambda x: -x[1])
            lines = [f"📊 *Activity Summary — This Week*\n"]
            lines.append(f"💬 *Total messages:* {len(chats)}")
            lines.append(f"\n*Most used features:*")
            intent_labels = {
                "add_expense": "💰 Expense Tracking",
                "view_expenses": "📊 Expense Summary",
                "price_check": "🛒 Price Check",
                "price_alert_set": "🔔 Price Alert",
                "research_search": "📄 Research Papers",
                "research_download": "⬇️ Paper Download",
                "investment_guide": "💼 Investment Guide",
                "market_news": "📈 Market News",
                "ai_news": "🤖 AI News",
                "weekly_report": "📋 Weekly Report",
                "general_chat": "💬 General Chat",
            }
            for intent, count in sorted_intents[:5]:
                label = intent_labels.get(intent, intent)
                lines.append(f"   {label}: {count}x")
        else:
            lines = ["📊 *Activity Summary — This Week*\n\nNo activity recorded this week."]

        reports.append({"service": "📊 Activity", "message": "\n".join(lines)})
    except Exception as e:
        logger.error(f"Activity report error: {e}")

    # ── 4. INVESTMENT TIP OF THE WEEK ─────────────────────
    try:
        tip = summarize_for_weekly_report(
            "Investment",
            "Give one actionable investment tip for Indian investors for the week ahead. Focus on SIP, mutual funds, or equity."
        )
        inv_msg = f"💼 *Investment Tip — This Week*\n\n{tip}\n\n_⚠️ Not SEBI-registered financial advice._"
        reports.append({"service": "💼 Investment", "message": inv_msg})
    except Exception as e:
        logger.error(f"Investment report error: {e}")

    return reports
