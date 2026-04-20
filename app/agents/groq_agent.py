# app/agents/groq_agent.py
import json
import re
from groq import Groq
from app.config import settings
from loguru import logger

client = Groq(api_key=settings.GROQ_API_KEY)

INTENTS = {
    "add_expense":       "User is logging/recording an expense or purchase",
    "view_expenses":     "User wants to see expense summary, history, or chart",
    "budget_set":        "User wants to set a monthly budget",
    "price_check":       "User wants to check current price of a product on Amazon",
    "price_alert_set":   "User wants to track a product price and get notified",
    "view_alerts":       "User wants to see their active price alerts",
    "research_search":   "User wants to search for research papers",
    "research_download": "User wants to download a specific research paper by number or name",
    "investment_guide":  "User wants investment/savings/financial advice",
    "sip_calculator":    "User wants to calculate SIP, lumpsum, or compound interest returns",
    "market_news":       "User wants stock market updates, trends, stock prices",
    "ai_news":           "User wants latest AI/technology news",
    "currency_convert":  "User wants to convert currency amounts (e.g. USD to INR)",
    "set_reminder":      "User wants to set a reminder or alarm for a future time",
    "view_reminders":    "User wants to see their upcoming reminders",
    "split_expense":     "User wants to split a bill or expense among people",
    "set_news_digest":   "User wants to set up a personalised daily news digest with specific topics",
    "weekly_report":     "User wants their weekly report across all services",
    "pdf_export":        "User wants to export the last response as a PDF",
    "general_chat":      "General conversation or anything else",
}

SYSTEM_PROMPT = """You are AssistBot — a smart AI assistant on Telegram.

You help users with:
1. 💰 Expense tracking & charts
2. 🛒 Amazon price tracking & alerts
3. 📄 Research papers (ArXiv)
4. 💼 Investment guidance & SIP calculator
5. 📊 Market news & stock prices
6. 🤖 AI/tech news
7. 💱 Currency conversion
8. 📅 Reminders & calendar
9. 🤝 Bill splitting
10. 📰 Personalised news digest
11. 📋 Weekly reports

Communication rules:
- Be concise, clear, friendly
- Use emojis for visual clarity
- Use INR (₹) for Indian market
- For investment: always add "Not SEBI-registered advice"
- Remember context from previous messages
"""


def detect_intent(user_message: str, chat_history: list = None) -> dict:
    intent_list = "\n".join([f"- {k}: {v}" for k, v in INTENTS.items()])

    # Build history string — use more context and longer excerpts so follow-ups work
    history_str = ""
    if chat_history:
        recent = chat_history[-6:]   # last 6 turns (3 exchanges)
        lines = []
        for h in recent:
            role    = h["role"]
            # Use more of the content so topic is visible
            excerpt = h["content"][:300].replace("\n", " ")
            lines.append(f"{role}: {excerpt}")
        history_str = "\n".join(lines)

    # Detect if this looks like a follow-up (short message referencing "it", "this", "that", etc.)
    followup_words = ["it", "this", "that", "them", "these", "those", "more", "further",
                      "elaborate", "explain more", "how to", "how can i", "why", "what else",
                      "continue", "go on", "tell me more", "and", "also", "what about",
                      "how do i", "how does", "can you", "please", "next step", "automate"]
    msg_lower = user_message.lower().strip()
    is_short_followup = (
        len(user_message.split()) <= 8 and
        any(msg_lower.startswith(w) or f" {w} " in f" {msg_lower} " for w in followup_words)
    )

    prompt = f"""Analyze this message and return JSON.

Recent conversation (read carefully — the user may be following up on a previous topic):
{history_str}

Current user message: "{user_message}"

Available intents:
{intent_list}

CRITICAL RULES:
1. "download <paper>" or "<paper> download" → research_download, paper_title = exact name
2. Just a number "3" after paper list → research_download, paper_index = that number
3. "top N papers on X" → research_search, query = full query
4. "convert X USD to INR", "X dollars in rupees" → currency_convert
5. "remind me to X at Y" or "set reminder" → set_reminder
6. "split X for Y N ways" or "split bill" → split_expense
7. "SIP calculator", "invest X/month at Y% for Z years" → sip_calculator
8. "my news topics", "daily digest", "subscribe to news" → set_news_digest
9. "show chart", "expense chart", "visualise expenses" → view_expenses (chart=true)
10. FOLLOW-UP RULE (MOST IMPORTANT): If the message is short (under 8 words) AND uses words
    like "how to avoid it", "how can I", "how to automate it", "elaborate", "tell me more",
    "what else", "why", "next steps" — it is almost certainly a follow-up to the PREVIOUS
    assistant message. In that case, set intent = general_chat so the context is preserved.
    DO NOT classify short follow-ups as investment_guide, market_news, etc. just because
    those words appeared in a previous assistant response.
11. Only classify as a specific intent (add_expense, price_check, etc.) if the CURRENT message
    CLEARLY and EXPLICITLY requests that action — not based on what was discussed before.
    Follow-up = {str(is_short_followup).lower()}

Return ONLY valid JSON:
{{
  "intent": "<one of the intent keys>",
  "confidence": <0.0-1.0>,
  "entities": {{
    "product_name": "<if price tracking/check, else null>",
    "target_price": <number or null>,
    "use_weekly_low": <true/false>,
    "amount": <number or null>,
    "currency": "INR",
    "category": "<expense category or null>",
    "description": "<expense description or null>",
    "ticker": "<stock symbol or null>",
    "paper_title": "<exact paper title if mentioned, else null>",
    "paper_index": <integer if user selected paper by number, else null>,
    "query": "<full search/news query, or null>",
    "days": <number of days for reports, default 7>,
    "show_chart": <true if user wants visual chart, else false>,
    "from_currency": "<source currency code or null>",
    "to_currency": "<target currency code or null>",
    "reminder_text": "<what to remind about, or null>",
    "news_topics": ["<topic1>", "<topic2>"],
    "digest_hour": <hour 0-23 or null>,
    "num_people": <integer for split, or null>,
    "rate": <interest rate as number or null>,
    "years": <duration in years or null>,
    "lumpsum": <true if lumpsum investment, false if monthly SIP>
  }}
}}

Return ONLY valid JSON, no explanation."""

    try:
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=600,
        )
        raw = resp.choices[0].message.content.strip()
        raw = re.sub(r"```json|```", "", raw).strip()
        return json.loads(raw)
    except Exception as e:
        logger.error(f"Intent detection error: {e}")
        return {"intent": "general_chat", "confidence": 0.5, "entities": {}}


def generate_response(user_message: str, context: str = "", chat_history: list = None, intent: str = "general_chat") -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if chat_history:
        for turn in chat_history[-8:]:
            messages.append({"role": turn["role"], "content": turn["content"]})
    user_content = user_message
    if context:
        user_content = f"User request: {user_message}\n\nContext:\n{context}\n\nProvide a helpful, accurate response."
    messages.append({"role": "user", "content": user_content})
    try:
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL, messages=messages,
            temperature=0.7, max_tokens=1500,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Response generation error: {e}")
        return "Sorry, I encountered an error. Please try again."


def categorize_expense(description: str, amount: float) -> dict:
    prompt = f"""Categorize this expense and give a brief saving tip.
Description: "{description}"
Amount: Rs.{amount}
Return ONLY valid JSON:
{{"category": "<Food/Transport/Shopping/Healthcare/Entertainment/Education/Utilities/Investment/Personal/Other>",
  "saving_tip": "<one short practical tip, max 15 words>"}}"""
    try:
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1, max_tokens=150,
        )
        raw = re.sub(r"```json|```", "", resp.choices[0].message.content.strip()).strip()
        return json.loads(raw)
    except Exception:
        return {"category": "Other", "saving_tip": ""}


def generate_investment_advice(user_profile: dict, chat_history: list = None) -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if chat_history:
        for turn in (chat_history or [])[-6:]:
            messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": f"""Give investment advice for this profile:
{json.dumps(user_profile, indent=2)}

Provide:
1. Recommended allocation (% in each asset class)
2. Safe options (Low risk) with expected returns
3. Growth options (Medium-High risk) with expected returns
4. Total expected maturity amount
5. Specific action steps

Add: "This is educational guidance only, not SEBI-registered financial advice."
Be specific with INR amounts."""})
    try:
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL, messages=messages,
            temperature=0.6, max_tokens=1500,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Investment advice error: {e}")
        return "Unable to generate investment advice right now."


def summarize_for_weekly_report(service: str, data: str) -> str:
    prompt = f"""Create a concise weekly summary for the {service} service.
Data: {data}
Write 3-5 bullet points. Use emojis. Be actionable and insightful."""
    try:
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.5, max_tokens=400,
        )
        return resp.choices[0].message.content.strip()
    except Exception:
        return f"No {service} data available this week."
