# app/services/message_processor.py
import re
from datetime import datetime
from sqlalchemy.orm import Session
from app.agents.groq_agent import detect_intent, generate_response, generate_investment_advice
from app.services.expense_service import (
    get_or_create_user, add_expense, get_expense_summary, format_expense_summary
)
from app.services.price_service import (
    compare_prices, search_amazon_product, should_trigger_alert
)
from app.services.arxiv_service import (
    smart_search, format_paper_list, download_paper_to_file, format_paper_detail
)
from app.services.news_service import (
    get_ai_news_summary, get_stock_info, get_market_overview, search_news
)
from app.services.report_service import generate_weekly_report
from app.services.extras_service import (
    parse_currency_message, convert_currency, format_currency_result,
    parse_reminder_time, extract_reminder_text, create_reminder, list_reminders,
    parse_split, save_split, format_split,
    set_digest_preferences, get_personalised_digest, parse_digest_update_time,
    parse_sip_message, format_sip_result,
    generate_expense_chart,
)
from app.models.database import ChatHistory, PriceAlert, User
from loguru import logger

USER_SESSION: dict[str, dict] = {}


def _session(user_id: str) -> dict:
    if user_id not in USER_SESSION:
        USER_SESSION[user_id] = {}
    return USER_SESSION[user_id]


# Short follow-up trigger words — if message is short AND starts with these,
# skip Groq intent detection and go straight to context-aware general_chat
_FOLLOWUP_STARTERS = (
    "how to", "how can i", "how do i", "how does", "how did",
    "what about", "what else", "what if", "why ", "why?",
    "tell me more", "elaborate", "explain more", "can you explain",
    "give me", "give an example", "next step", "steps to",
    "and how", "and what", "also ", "continue", "go on",
    "automate", "implement", "so how", "so what",
)

def _is_followup(message: str, session: dict) -> bool:
    """Return True if this looks like a follow-up to the previous response."""
    if not session.get("last_response"):
        return False
    msg   = message.lower().strip()
    words = msg.split()
    if len(words) > 10:        # long messages are explicit — let Groq decide
        return False
    return any(msg.startswith(s) or f" {s}" in f" {msg}" for s in _FOLLOWUP_STARTERS)


async def process_message(
    db: Session, platform_id: str, message_text: str, user_name: str = None
) -> dict:
    user    = get_or_create_user(db, platform_id, user_name)
    session = _session(platform_id)

    history = (
        db.query(ChatHistory)
        .filter(ChatHistory.user_id == user.id)
        .order_by(ChatHistory.created_at.desc())
        .limit(12).all()
    )
    chat_history = [{"role": h.role, "content": h.content} for h in reversed(history)]

    # ── Fast-path: short follow-up → skip Groq intent, answer in context ──
    if _is_followup(message_text, session):
        logger.info(f"[{platform_id}] fast-path follow-up detected")
        last_intent   = session.get("last_intent", "general_chat")
        last_response = session.get("last_response", "")
        context = (
            f"The user is following up on this previous response about '{last_intent}':\n"
            f"{last_response[:1200]}"
        )
        answer = generate_response(message_text, context=context, chat_history=chat_history)
        result = {"text": answer}
        _save_chat(db, user.id, message_text, answer, "general_chat")
        session["last_response"] = answer
        session["last_intent"]   = "general_chat"
        return result

    # ── Normal path: Groq intent detection ────────────────────────────────
    intent_data = detect_intent(message_text, chat_history)
    intent      = intent_data.get("intent", "general_chat")
    entities    = intent_data.get("entities", {})
    logger.info(f"[{platform_id}] intent={intent} entities={entities}")

    result = await _route(db, user, session, intent, entities, message_text, chat_history)

    _save_chat(db, user.id, message_text, result.get("text", ""), intent)
    if result.get("text"):
        session["last_response"] = result["text"]
        session["last_intent"]   = intent
    return result


def _extract_count(message: str, default: int = 10) -> int:
    m = re.search(r'\b(top|best|give me|show|find)?\s*(\d+)\b', message, re.IGNORECASE)
    if m:
        n = int(m.group(2))
        if 1 <= n <= 20:
            return n
    return default


def _extract_product(message: str) -> str:
    for p in [
        r'(?:track|check|price of|price for|how much is|search)\s+(.+?)(?:\s+price|\s+on amazon|,|$)',
        r'(.+?)\s+(?:price|cost)',
    ]:
        m = re.search(p, message, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return ""


def _save_chat(db, user_id, user_msg, bot_msg, intent):
    try:
        db.add(ChatHistory(user_id=user_id, role="user",      content=user_msg[:2000], intent=intent))
        db.add(ChatHistory(user_id=user_id, role="assistant", content=bot_msg[:2000],  intent=intent))
        db.commit()
    except Exception as e:
        logger.error(f"Save chat: {e}")
        db.rollback()


async def _route(db, user, session, intent, entities, message, history) -> dict:

    # ── ADD EXPENSE ───────────────────────────────────────
    if intent == "add_expense":
        amount      = entities.get("amount")
        description = entities.get("description") or entities.get("query") or message
        if not amount:
            for pat in [r'(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d{1,2})?)',
                        r'([\d,]+(?:\.\d{1,2})?)\s*(?:₹|rs|rupees?)']:
                m = re.search(pat, message, re.IGNORECASE)
                if m:
                    amount = float(m.group(1).replace(",", ""))
                    break
        if amount:
            r = await add_expense(db, user.id, float(amount), description, entities.get("category"))
            return {"text": r["message"]}
        return {"text": "💬 How much did you spend?\nExample: _Spent ₹250 on lunch_"}

    # ── VIEW EXPENSES + CHART ─────────────────────────────
    elif intent == "view_expenses":
        days       = int(entities.get("days") or 30)
        summary    = get_expense_summary(db, user.id, days=days)
        text       = format_expense_summary(summary, days=days, budget=user.monthly_budget)
        show_chart = entities.get("show_chart") or any(
            w in message.lower() for w in ["chart", "graph", "visual", "plot"]
        )
        if show_chart:
            chart_path = generate_expense_chart(summary, user_name=user.name or "User")
            if chart_path:
                return {"text": text, "file_path": chart_path, "file_type": "image"}
        return {"text": text}

    # ── SET BUDGET ────────────────────────────────────────
    elif intent == "budget_set":
        amount = entities.get("amount")
        if amount:
            user.monthly_budget = float(amount)
            db.commit()
            return {"text": f"✅ Monthly budget set to *₹{float(amount):,.0f}*"}
        return {"text": "💬 Example: _Set budget ₹30000_"}

    # ── PRICE CHECK ───────────────────────────────────────
    elif intent == "price_check":
        product = entities.get("product_name") or _extract_product(message)
        if not product:
            return {"text": "🛒 Which product?\nExample: _Check iPhone 15 price_"}
        return {"text": await compare_prices(product)}

    # ── PRICE ALERT ───────────────────────────────────────
    elif intent == "price_alert_set":
        product    = entities.get("product_name") or _extract_product(message)
        target     = entities.get("target_price")
        use_weekly = entities.get("use_weekly_low", False)
        if not product or len(product) > 100 or any(
            w in product.lower() for w in ["show me","what","how to","tell me","give me"]
        ):
            return {"text": "🛒 Which product to track?\nExample: _Track Samsung S24, alert below ₹60000_"}
        results   = await search_amazon_product(product)
        priced    = [r for r in results if r.get("price")]
        live_price, product_url = None, None
        if priced:
            best = min(priced, key=lambda x: x["price"])
            live_price, product_url = best["price"], best["url"]
        alert = PriceAlert(
            user_id=user.id, product_name=product, product_url=product_url,
            target_price=float(target) if target else None,
            use_weekly_low=bool(use_weekly), current_price=live_price,
        )
        db.add(alert); db.commit()
        lines = ["🔔 *Price Alert Set!*\n", f"📦 *Product:* {product}"]
        if live_price: lines.append(f"💰 *Current Price:* ₹{live_price:,.0f}")
        if product_url: lines.append(f"🔗 {product_url}")
        if target:      lines.append(f"🎯 *Alert when below:* ₹{float(target):,.0f}")
        elif use_weekly: lines.append("📊 *Tracking:* Weekly price low")
        lines.append("\n✅ I'll check every hour and notify you!")
        return {"text": "\n".join(lines)}

    # ── VIEW ALERTS ───────────────────────────────────────
    elif intent == "view_alerts":
        alerts = db.query(PriceAlert).filter(
            PriceAlert.user_id == user.id, PriceAlert.is_active == True
        ).all()
        if not alerts:
            return {"text": "🔔 No active alerts.\n\nStart: _Track iPhone price, alert below ₹70000_"}
        lines = ["🔔 *Your Active Price Alerts*\n"]
        for i, a in enumerate(alerts, 1):
            current = f"₹{a.current_price:,.0f}" if a.current_price else "Not checked yet"
            target  = f"₹{a.target_price:,.0f}" if a.target_price else "Weekly low"
            lines.append(f"*{i}.* {a.product_name[:40]}")
            lines.append(f"   💰 Current: {current} | 🎯 Target: {target}\n")
        return {"text": "\n".join(lines)}

    # ── RESEARCH SEARCH ───────────────────────────────────
    elif intent == "research_search":
        count  = _extract_count(message, default=5)
        query  = entities.get("paper_title") or entities.get("query") or _clean_research_query(message)
        if not query:
            return {"text": "📄 What topic?\nExample: _Top 5 papers on BERT_"}
        papers = await smart_search(query, max_results=count)
        session["last_papers"] = papers
        session["last_query"]  = query
        return {"text": format_paper_list(papers, query, max_results=count)}

    # ── RESEARCH DOWNLOAD ─────────────────────────────────
    elif intent == "research_download":
        paper_index = entities.get("paper_index")
        paper_title = entities.get("paper_title") or entities.get("query")
        if not paper_index:
            m = re.search(r'\b(\d+)\b', message)
            if m: paper_index = int(m.group(1))
        if paper_index and session.get("last_papers"):
            idx    = int(paper_index) - 1
            papers = session["last_papers"]
            if 0 <= idx < len(papers):
                paper    = papers[idx]
                detail   = format_paper_detail(paper)
                filepath = await download_paper_to_file(paper["arxiv_id"], paper["title"])
                if filepath:
                    return {"text": detail, "file_path": filepath, "file_type": "pdf"}
                return {"text": f"{detail}\n\n❌ Download failed.\n{paper['pdf_url']}"}
            return {"text": f"❌ Enter a number between 1 and {len(papers)}."}
        if paper_title:
            papers = await smart_search(paper_title, max_results=1)
            if papers:
                paper    = papers[0]
                filepath = await download_paper_to_file(paper["arxiv_id"], paper["title"])
                detail   = format_paper_detail(paper)
                if filepath:
                    return {"text": detail, "file_path": filepath, "file_type": "pdf"}
                return {"text": f"{detail}\n\n❌ Download failed.\n{paper['pdf_url']}"}
        if session.get("last_papers"):
            return {"text": "📄 Which number?\nExample: _Download 2_"}
        return {"text": "📄 Search first.\nExample: _Top 5 papers on BERT_"}

    # ── INVESTMENT GUIDE ──────────────────────────────────
    elif intent == "investment_guide":
        profile = session.get("investment_profile", {})
        for pat in [
            r'(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?(?:k|lakh|l)?)',
            r'\b([\d,]+(?:\.\d+)?(?:k|lakh|l)?)\s*(?:per month|/month|monthly|pm\b)',
            r'\b(\d[\d,]{3,})\b',
        ]:
            m = re.search(pat, message, re.IGNORECASE)
            if m:
                raw    = m.group(1).lower().replace(",","").strip()
                digits = re.sub(r'[^\d.]', '', raw)
                if not digits: continue
                try:
                    val = float(digits)
                    if 'lakh' in raw or (raw.endswith('l') and len(raw) > 1): val *= 100000
                    elif raw.endswith('k'): val *= 1000
                    if val > 0: profile["amount"] = val; break
                except ValueError: continue
        dur_m = re.search(r'(\d+)\s*(?:year|yr)s?', message, re.IGNORECASE)
        if dur_m: profile["duration_years"] = int(dur_m.group(1))
        if any(w in message.lower() for w in ["wealth","grow","returns"]): profile["goal"] = "wealth creation"
        elif any(w in message.lower() for w in ["retire","retirement"]): profile["goal"] = "retirement"
        elif any(w in message.lower() for w in ["short","emergency","quick"]): profile["goal"] = "short-term"
        if any(w in message.lower() for w in ["safe","low risk","fd","conservative"]): profile["risk"] = "low"
        elif any(w in message.lower() for w in ["aggressive","high return","high risk"]): profile["risk"] = "high"
        else: profile.setdefault("risk", "medium")
        session["investment_profile"] = profile
        if not profile.get("amount"):
            return {"text": (
                "💼 *Investment Guide*\n\n"
                "Tell me:\n"
                "1. 💰 How much? _(monthly/lumpsum)_\n"
                "2. ⏱ How long? _(years)_\n"
                "3. 📊 Risk? _(safe/moderate/aggressive)_\n"
                "4. 🎯 Goal? _(wealth/retirement/short-term)_\n\n"
                "_Example: 10000 per month, 5 years, aggressive, wealth_"
            )}
        advice = generate_investment_advice(profile, chat_history=history)
        return {"text": advice}

    # ── SIP CALCULATOR — supports inflation follow-ups ────
    elif intent == "sip_calculator":
        last_sip = session.get("last_sip_params")

        # Check if this is a follow-up modification (inflation, rate change, etc.)
        is_followup = any(w in message.lower() for w in [
            "inflation", "adjust", "real value", "today's money",
            "what will be", "value of money", "purchasing power",
            "change rate", "at %", "same but"
        ])

        if is_followup and last_sip:
            # Merge new params onto previous ones
            params = dict(last_sip)

            # Extract inflation
            m = re.search(r'inflation\s*(?:of|at|@|=)?\s*(\d+(?:\.\d+)?)\s*%', message, re.IGNORECASE)
            if m:
                params["inflation"] = float(m.group(1))
            elif "inflation" in message.lower():
                params["inflation"] = 6.0   # default India CPI assumption

            # Extract new rate
            rate_m = re.search(r'(\d+(?:\.\d+)?)\s*%', message)
            if rate_m and "inflation" not in message.lower():
                params["rate"] = float(rate_m.group(1))

            # Extract new years
            yr_m = re.search(r'(\d+)\s*(?:year|yr)s?', message, re.IGNORECASE)
            if yr_m:
                params["years"] = int(yr_m.group(1))

            session["last_sip_params"] = params
            return {"text": format_sip_result(params)}

        # Fresh calculation
        params = parse_sip_message(message)
        if not params:
            amount = entities.get("amount")
            rate   = entities.get("rate")
            years  = entities.get("years")
            if amount and rate and years:
                params = {"amount": float(amount), "rate": float(rate),
                          "years": int(years), "lumpsum": bool(entities.get("lumpsum", False)),
                          "inflation": 0.0}

        if not params:
            # Show help only if no previous SIP in session
            if not last_sip:
                return {"text": (
                    "📊 *SIP Calculator*\n\n"
                    "• Monthly: _invest ₹5000/month at 12% for 10 years_\n"
                    "• Lumpsum: _invest ₹1 lakh lumpsum at 15% for 5 years_\n"
                    "• With inflation: _invest ₹5000/month at 12% for 10 years with 6% inflation_"
                )}
            # Treat as follow-up
            params = dict(last_sip)
            if "inflation" in message.lower():
                params["inflation"] = 6.0

        session["last_sip_params"] = params
        return {"text": format_sip_result(params)}

    # ── CURRENCY CONVERT ──────────────────────────────────
    elif intent == "currency_convert":
        parsed = parse_currency_message(message)
        if not parsed:
            amount = entities.get("amount")
            fc, tc = entities.get("from_currency"), entities.get("to_currency")
            if amount and fc and tc:
                parsed = {"amount": float(amount), "from_currency": fc, "to_currency": tc}
        if not parsed:
            return {"text": "💱 Example: _Convert 500 USD to INR_"}
        result = await convert_currency(parsed["amount"], parsed["from_currency"], parsed["to_currency"])
        return {"text": format_currency_result(result)}

    # ── SET REMINDER ──────────────────────────────────────
    elif intent == "set_reminder":
        reminder_text = entities.get("reminder_text") or extract_reminder_text(message)
        remind_at_utc = parse_reminder_time(message)
        if not reminder_text or not remind_at_utc:
            return {"text": "📅 Example: _Remind me to check TCS tomorrow at 9am_\n\nor _Remind me in 2 hours_"}
        create_reminder(db, user.id, reminder_text, remind_at_utc)
        from app.services.extras_service import to_ist
        ist_time = to_ist(remind_at_utc)
        return {"text": (
            f"📅 *Reminder Set!*\n\n"
            f"🔔 *Reminder:* {reminder_text}\n"
            f"🕐 *When:* {ist_time.strftime('%d %b %Y, %I:%M %p')} IST\n\n"
            f"✅ I'll notify you on time!"
        )}

    # ── VIEW REMINDERS ────────────────────────────────────
    elif intent == "view_reminders":
        return {"text": list_reminders(db, user.id)}

    # ── SPLIT EXPENSE ─────────────────────────────────────
    elif intent == "split_expense":
        split_data = parse_split(message)
        if not split_data:
            return {"text": (
                "🤝 *Split Expense*\n\n"
                "• _Split ₹1200 pizza 4 ways_\n"
                "• _Split 3000 dinner between Alice, Bob, Charlie_"
            )}
        save_split(db, user.id, split_data)
        return {"text": format_split(split_data)}

    # ── NEWS DIGEST SETUP / UPDATE ────────────────────────
    elif intent == "set_news_digest":
        # First check: is user only updating the time?
        new_hour = parse_digest_update_time(message)
        if new_hour is not None:
            result_text = set_digest_preferences(db, user.id, [], new_hour, update_time_only=True)
            return {"text": result_text}

        # Full setup with topics
        topics = entities.get("news_topics", [])
        hour   = int(entities.get("digest_hour") or 8)
        if not topics:
            topic_match = re.findall(
                r'\b(AI|tech|crypto|finance|market|health|sports?|science|'
                r'politics?|business|startup|stocks?|economy)\b',
                message, re.IGNORECASE
            )
            topics = list(dict.fromkeys([t.lower() for t in topic_match]))  # dedupe, preserve order
        if not topics:
            return {"text": (
                "📰 *Personalised News Digest*\n\n"
                "Tell me your topics:\n"
                "_Set daily digest for AI, crypto, finance at 8am_\n\n"
                "Available: AI, tech, crypto, finance, market, health, "
                "sports, science, politics, business, startups, stocks, economy"
            )}
        return {"text": set_digest_preferences(db, user.id, topics, hour)}

    # ── MARKET / STOCKS ───────────────────────────────────
    elif intent == "market_news":
        ticker = entities.get("ticker")
        if ticker:
            return {"text": await get_stock_info(ticker)}
        if any(w in message.lower() for w in ["overview","nifty","sensex","market"]):
            return {"text": await get_market_overview()}
        return {"text": await search_news(entities.get("query") or message)}

    # ── AI NEWS ───────────────────────────────────────────
    elif intent == "ai_news":
        count = _extract_count(message, default=5)
        return {"text": await get_ai_news_summary(max_stories=count)}

    # ── WEEKLY REPORT ─────────────────────────────────────
    elif intent == "weekly_report":
        reports = generate_weekly_report(db, user.id, user_name=user.name or "User")
        return {"text": "📋 *Generating your weekly report...*", "multi": reports}

    # ── PDF EXPORT ────────────────────────────────────────
    elif intent == "pdf_export":
        last = session.get("last_response", "")
        if not last:
            return {"text": "❌ No recent response to export."}
        title_map = {
            "view_expenses":"Expense Summary","weekly_report":"Weekly Report",
            "investment_guide":"Investment Guide","sip_calculator":"SIP Calculation",
            "market_news":"Market Report","ai_news":"AI News","research_search":"Research Papers",
            "currency_convert":"Currency Report","document_analysis":"Document Analysis",
        }
        title = title_map.get(session.get("last_intent",""), "Report")
        from app.utils.pdf_export import text_to_pdf
        filepath = text_to_pdf(last, title=title, user_name=user.name or "User")
        return {"text": f"📄 *{title}* exported!", "file_path": filepath, "file_type": "pdf"}

    # ── GENERAL CHAT — with full context memory ──────────
    else:
        # Bare number → download paper
        if session.get("last_papers") and re.fullmatch(r'\s*\d+\s*', message):
            return await _route(db, user, session, "research_download",
                                {"paper_index": int(message.strip())}, message, history)

        last_intent   = session.get("last_intent", "")
        last_response = session.get("last_response", "")

        # Always pass previous context so the LLM knows what topic was being discussed
        context = ""
        if last_response:
            context = (
                f"The user is continuing a conversation about '{last_intent}'\n"
                f"Previous assistant response:\n{last_response[:1500]}"
            )

        return {"text": generate_response(message, context=context, chat_history=history)}


def _clean_research_query(message: str) -> str:
    cleaned = re.sub(
        r'\b(top|best|give me|find|search for|show|list|papers?|articles?|research|'
        r'on|about|in|for|the|domain|field|related to|regarding)\b',
        ' ', message, flags=re.IGNORECASE
    )
    return re.sub(r'\s+', ' ', cleaned).strip() or message
