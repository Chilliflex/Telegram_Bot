# app/services/extras_service.py
import os
import re
import io
import json
import asyncio
import httpx
from datetime import datetime, timedelta, timezone
from typing import Optional
from loguru import logger

# India Standard Time offset
IST_OFFSET = timedelta(hours=5, minutes=30)

def now_ist() -> datetime:
    """Current time in IST (naive datetime, IST)."""
    return datetime.utcnow() + IST_OFFSET

def to_utc(ist_dt: datetime) -> datetime:
    """Convert a naive IST datetime to naive UTC datetime for DB storage."""
    return ist_dt - IST_OFFSET

def to_ist(utc_dt: datetime) -> datetime:
    """Convert naive UTC datetime (from DB) to IST for display."""
    return utc_dt + IST_OFFSET


# ══════════════════════════════════════════════════════════
# 1. BILL / INVOICE SCANNER
# ══════════════════════════════════════════════════════════

async def scan_bill(image_path: str, groq_client, model: str) -> dict:
    ocr_text = ""
    try:
        from PIL import Image
        import pytesseract
        img = Image.open(image_path)
        ocr_text = pytesseract.image_to_string(img)
    except Exception:
        pass

    if not ocr_text.strip():
        return {"error": "Could not read text from image. Please ensure the image is clear."}

    prompt = f"""You are analyzing a bill/receipt. Extract all information from this OCR text.

OCR Text:
{ocr_text[:3000]}

Return ONLY valid JSON:
{{
  "vendor": "<restaurant/shop name or null>",
  "date": "<date if visible or null>",
  "items": [
    {{"name": "<item name>", "qty": <quantity>, "amount": <price as number>}}
  ],
  "subtotal": <number or null>,
  "tax": <number or null>,
  "total": <total amount as number>,
  "currency": "INR"
}}

If you cannot determine a value, use null. All amounts must be numbers only."""

    try:
        resp = groq_client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1, max_tokens=800,
        )
        raw = re.sub(r"```json|```", "", resp.choices[0].message.content.strip()).strip()
        return json.loads(raw)
    except Exception as e:
        logger.error(f"Bill scan error: {e}")
        return {"error": str(e), "ocr_text": ocr_text}


def format_bill_result(bill: dict) -> str:
    if bill.get("error"):
        return f"❌ Could not scan bill: {bill['error']}"
    lines = ["🧾 *Bill Scanned Successfully!*\n"]
    if bill.get("vendor"):
        lines.append(f"🏪 *Vendor:* {bill['vendor']}")
    if bill.get("date"):
        lines.append(f"📅 *Date:* {bill['date']}")
    items = bill.get("items", [])
    if items:
        lines.append("\n*Items:*")
        for item in items:
            amt  = item.get("amount")
            qty  = item.get("qty", 1)
            name = item.get("name", "?")
            lines.append(f"  • {name} × {qty} = ₹{float(amt):,.2f}" if amt else f"  • {name}")
    if bill.get("subtotal"):
        lines.append(f"\n💵 *Subtotal:* ₹{float(bill['subtotal']):,.2f}")
    if bill.get("tax"):
        lines.append(f"🏛 *Tax:* ₹{float(bill['tax']):,.2f}")
    total = bill.get("total")
    if total:
        lines.append(f"💰 *Total: ₹{float(total):,.2f}*")
    lines.append("\n✅ *Log this as an expense?*")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════
# 2. CALENDAR REMINDERS — fixed timezone (always IST)
# ══════════════════════════════════════════════════════════

def parse_reminder_time(message: str) -> Optional[datetime]:
    """
    Parse natural language time → returns naive UTC datetime for DB storage.
    All parsing is done in IST, then converted to UTC.
    """
    now_i = now_ist()   # current time in IST
    msg   = message.lower()

    # "in X hours/minutes"
    m = re.search(r'in\s+(\d+)\s*(hour|hr|minute|min)s?', msg)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = timedelta(hours=n) if 'hour' in unit or 'hr' in unit else timedelta(minutes=n)
        return to_utc(now_i + delta)

    # Extract time component: "8:25pm", "20:25", "9am", "11:00"
    time_match = re.search(r'(\d{1,2}):(\d{2})\s*(am|pm)?|(\d{1,2})\s*(am|pm)', msg)
    hour, minute = None, 0

    if time_match:
        if time_match.group(1) is not None:         # HH:MM format
            hour   = int(time_match.group(1))
            minute = int(time_match.group(2))
            ampm   = time_match.group(3)
        else:                                        # Hpm / Ham format
            hour   = int(time_match.group(4))
            minute = 0
            ampm   = time_match.group(5)

        if ampm:
            if ampm == 'pm' and hour != 12:
                hour += 12
            elif ampm == 'am' and hour == 12:
                hour = 0

    # Date base in IST
    if 'tomorrow' in msg:
        base = now_i + timedelta(days=1)
    elif 'today' in msg:
        base = now_i
    else:
        weekdays = {'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3,
                    'friday': 4, 'saturday': 5, 'sunday': 6}
        days_ahead = None
        for day_name, day_num in weekdays.items():
            if day_name in msg:
                diff = (day_num - now_i.weekday()) % 7
                days_ahead = diff if diff > 0 else 7
                break
        base = now_i + timedelta(days=days_ahead) if days_ahead else now_i

    if hour is not None:
        ist_remind = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # If time has already passed today, push to same time tomorrow
        if ist_remind <= now_i and 'today' not in msg and 'tomorrow' not in msg:
            ist_remind += timedelta(days=1)
    else:
        ist_remind = base.replace(hour=9, minute=0, second=0, microsecond=0)

    return to_utc(ist_remind)


def extract_reminder_text(message: str) -> str:
    patterns = [
        r'remind(?:er)? (?:me )?to (.+?)(?:\s+(?:at|by|on|tomorrow|today|in \d))',
        r'remind(?:er)? (?:me )?to (.+?)$',
        r'reminder[:\s]+(.+?)(?:\s+(?:at|by|on|tomorrow|today|in \d))',
        r'reminder[:\s]+(.+?)$',
    ]
    for p in patterns:
        m = re.search(p, message, re.IGNORECASE)
        if m:
            text = m.group(1).strip().rstrip(' ,')
            if len(text) > 2:
                return text
    # Fallback: strip known time/reminder keywords
    text = re.sub(r'\b(remind me|reminder|set reminder|notify me|alert me)\b', '', message, flags=re.IGNORECASE)
    text = re.sub(r'\b(to|at|by)\b\s+\d+[:\d]*\s*(?:am|pm)?', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(tomorrow|today|tonight)\b', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\bin \d+ (?:hour|minute|min|hr)s?\b', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\s+', ' ', text).strip()
    return text if len(text) > 2 else message


def create_reminder(db, user_id: int, message: str, remind_at_utc: datetime):
    from app.models.database import Reminder
    r = Reminder(user_id=user_id, message=message, remind_at=remind_at_utc)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def get_due_reminders(db):
    """Return reminders due now (comparing UTC times)."""
    from app.models.database import Reminder
    now_utc = datetime.utcnow()
    return (
        db.query(Reminder)
        .filter(Reminder.remind_at <= now_utc, Reminder.is_sent == False)
        .all()
    )


def list_reminders(db, user_id: int) -> str:
    from app.models.database import Reminder
    reminders = (
        db.query(Reminder)
        .filter(Reminder.user_id == user_id, Reminder.is_sent == False)
        .order_by(Reminder.remind_at)
        .all()
    )
    if not reminders:
        return "📅 No upcoming reminders.\n\nSet one:\n_Remind me to check TCS tomorrow at 9am_"
    lines = ["📅 *Your Upcoming Reminders*\n"]
    for i, r in enumerate(reminders, 1):
        ist_time = to_ist(r.remind_at)
        lines.append(f"*{i}.* {r.message}")
        lines.append(f"   🕐 {ist_time.strftime('%d %b %Y, %I:%M %p')} IST\n")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════
# 3. VOICE MESSAGE TRANSCRIPTION
# ══════════════════════════════════════════════════════════

async def transcribe_voice(audio_path: str) -> str:
    try:
        from groq import Groq
        from app.config import settings
        client = Groq(api_key=settings.GROQ_API_KEY)
        with open(audio_path, "rb") as f:
            transcription = client.audio.transcriptions.create(
                model="whisper-large-v3", file=f, response_format="text",
            )
        text = transcription if isinstance(transcription, str) else transcription.text
        logger.info(f"Voice transcribed: {len(text)} chars")
        return text.strip()
    except Exception as e:
        logger.error(f"Voice transcription error: {e}")
        return ""


# ══════════════════════════════════════════════════════════
# 4. CURRENCY CONVERTER
# ══════════════════════════════════════════════════════════

async def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    from_c, to_c = from_currency.upper(), to_currency.upper()
    try:
        url = f"https://open.er-api.com/v6/latest/{from_c}"
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(url)
            data = resp.json()
        if data.get("result") == "success":
            rate = data.get("rates", {}).get(to_c)
            if rate:
                return {"from_amount": amount, "from_currency": from_c,
                        "to_amount": amount * rate, "to_currency": to_c,
                        "rate": rate, "updated": data.get("time_last_update_utc", "")}
    except Exception as e:
        logger.error(f"Currency API error: {e}")

    fallback = {"USD":83.5,"EUR":90.2,"GBP":105.8,"JPY":0.56,"CAD":61.5,
                "AUD":54.2,"SGD":62.1,"AED":22.7,"CHF":93.4,"CNY":11.5}
    if to_c == "INR" and from_c in fallback:
        rate = fallback[from_c]
        return {"from_amount":amount,"from_currency":from_c,"to_amount":amount*rate,
                "to_currency":"INR","rate":rate,"updated":"approximate"}
    if from_c == "INR" and to_c in fallback:
        rate = 1 / fallback[to_c]
        return {"from_amount":amount,"from_currency":"INR","to_amount":amount*rate,
                "to_currency":to_c,"rate":rate,"updated":"approximate"}
    return {"error": f"Could not convert {from_c} to {to_c}"}


def parse_currency_message(message: str) -> Optional[dict]:
    aliases = {
        "dollar":"USD","dollars":"USD","usd":"USD","euro":"EUR","euros":"EUR","eur":"EUR",
        "pound":"GBP","pounds":"GBP","gbp":"GBP","rupee":"INR","rupees":"INR","inr":"INR",
        "rs":"INR","yen":"JPY","jpy":"JPY","yuan":"CNY","cny":"CNY","dirham":"AED","aed":"AED",
        "sgd":"SGD","cad":"CAD","aud":"AUD","chf":"CHF",
    }
    def resolve(s): return aliases.get(s.lower(), s.upper())
    m = re.search(
        r'(?:convert\s+)?(\d[\d,]*(?:\.\d+)?)\s*([a-zA-Z]+)\s+(?:to|in|into)\s+([a-zA-Z]+)',
        message, re.IGNORECASE
    )
    if m:
        return {"amount": float(m.group(1).replace(",","")),
                "from_currency": resolve(m.group(2)), "to_currency": resolve(m.group(3))}
    return None


def format_currency_result(result: dict) -> str:
    if result.get("error"):
        return f"❌ {result['error']}\n\nTry: _Convert 500 USD to INR_"
    flags = {"USD":"🇺🇸","EUR":"🇪🇺","GBP":"🇬🇧","INR":"🇮🇳","JPY":"🇯🇵","AED":"🇦🇪",
             "SGD":"🇸🇬","CAD":"🇨🇦","AUD":"🇦🇺","CHF":"🇨🇭","CNY":"🇨🇳"}
    ff = flags.get(result["from_currency"], "💱")
    tf = flags.get(result["to_currency"],   "💱")
    note = " _(approximate)_" if "approx" in result.get("updated","") else ""
    return (f"💱 *Currency Conversion*\n\n"
            f"{ff} *{result['from_amount']:,.2f} {result['from_currency']}*\n"
            f"  ↓  (rate: {result['rate']:.4f})\n"
            f"{tf} *{result['to_amount']:,.2f} {result['to_currency']}*{note}\n\n"
            f"📅 Source: open.er-api.com")


# ══════════════════════════════════════════════════════════
# 5. EXPENSE CHARTS
# ══════════════════════════════════════════════════════════

def generate_expense_chart(summary: dict, user_name: str = "User") -> Optional[str]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.patches as mpatches

        by_cat = summary.get("by_category", {})
        if not by_cat:
            return None

        categories = list(by_cat.keys())
        amounts    = [by_cat[c] for c in categories]
        total      = sum(amounts)
        colors     = ["#4361EE","#3A0CA3","#7209B7","#F72585","#4CC9F0",
                      "#4895EF","#560BAD","#F3722C","#F8961E","#90BE6D"]

        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
        fig.patch.set_facecolor("#1a1a2e")
        fig.suptitle(f"{user_name}'s Expenses — Last {summary.get('days',30)} Days",
                     color="white", fontsize=14, fontweight="bold")

        ax1.set_facecolor("#16213e")
        bars = ax1.bar(range(len(categories)), amounts, color=colors[:len(categories)], width=0.6)
        ax1.set_xticks(range(len(categories)))
        ax1.set_xticklabels(categories, rotation=30, ha="right", color="white", fontsize=9)
        ax1.set_ylabel("Amount (Rs.)", color="white")
        ax1.tick_params(axis="y", colors="white")
        for sp in ["top","right"]: ax1.spines[sp].set_visible(False)
        for sp in ["bottom","left"]: ax1.spines[sp].set_color("#444")
        ax1.set_title("By Category", color="white")
        for bar, amt in zip(bars, amounts):
            ax1.text(bar.get_x()+bar.get_width()/2, bar.get_height()+total*0.01,
                     f"Rs.{amt:,.0f}", ha="center", va="bottom", color="white", fontsize=8)

        ax2.set_facecolor("#16213e")
        wedges, texts, autotexts = ax2.pie(
            amounts, autopct=lambda p: f"{p:.1f}%" if p > 5 else "",
            colors=colors[:len(categories)],
            wedgeprops={"width":0.5,"edgecolor":"#1a1a2e","linewidth":2},
            startangle=90, pctdistance=0.75,
        )
        for at in autotexts: at.set_color("white"); at.set_fontsize(8)
        ax2.text(0, 0, f"Rs.{total:,.0f}\nTotal", ha="center", va="center",
                 color="white", fontsize=11, fontweight="bold")
        patches = [mpatches.Patch(color=colors[i], label=f"{categories[i]}: Rs.{amounts[i]:,.0f}")
                   for i in range(len(categories))]
        ax2.legend(handles=patches, loc="lower center", bbox_to_anchor=(0.5,-0.3),
                   ncol=2, fontsize=8, labelcolor="white", facecolor="#16213e", edgecolor="#444")
        ax2.set_title("Distribution", color="white")

        plt.tight_layout()
        os.makedirs("data/charts", exist_ok=True)
        from datetime import datetime as dt
        filepath = f"data/charts/expense_chart_{dt.now().strftime('%Y%m%d_%H%M%S')}.png"
        plt.savefig(filepath, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
        plt.close()
        return filepath
    except ImportError:
        logger.warning("matplotlib not installed")
        return None
    except Exception as e:
        logger.error(f"Chart error: {e}")
        return None


# ══════════════════════════════════════════════════════════
# 6. SPLIT EXPENSES
# ══════════════════════════════════════════════════════════

def parse_split(message: str) -> Optional[dict]:
    m = re.search(
        r'split\s+(?:rs\.?|₹)?\s*(\d[\d,]*(?:\.\d+)?)\s+(?:for\s+)?(.+?)\s+'
        r'(?:(\d+)\s+ways?|between\s+(.+))',
        message, re.IGNORECASE
    )
    if not m:
        return None
    total       = float(m.group(1).replace(",",""))
    description = m.group(2).strip()
    num_ways, names_str = m.group(3), m.group(4)
    if names_str:
        names      = [n.strip() for n in re.split(r',|and', names_str) if n.strip()]
        people     = [{"name":n,"paid":False} for n in names]
        num_people = len(people)
    elif num_ways:
        num_people = int(num_ways)
        people = [{"name":f"Person {i+1}","paid":False} for i in range(num_people)]
    else:
        return None
    return {"total":total,"description":description,"num_people":num_people,
            "people":people,"per_person":round(total/num_people,2)}


def save_split(db, user_id: int, split_data: dict):
    from app.models.database import ExpenseSplit
    s = ExpenseSplit(
        user_id=user_id, description=split_data["description"],
        total=split_data["total"], per_person=split_data["per_person"],
        num_people=split_data["num_people"], people=split_data["people"],
    )
    db.add(s); db.commit(); db.refresh(s)
    return s


def format_split(split_data: dict) -> str:
    total, per = split_data["total"], split_data["per_person"]
    lines = [f"🤝 *Split: {split_data['description']}*\n",
             f"💰 *Total:* ₹{total:,.2f}",
             f"👥 *People:* {split_data['num_people']}",
             f"💵 *Each pays:* ₹{per:,.2f}\n",
             "*Who owes what:*"]
    for p in split_data["people"]:
        status = "✅ Paid" if p.get("paid") else f"⏳ Owes ₹{per:,.2f}"
        lines.append(f"  • {p['name']}: {status}")
    lines.append(f"\n_Everyone pays ₹{per:,.2f} for {split_data['description']}_")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════
# 7. PERSONALISED NEWS DIGEST
# ══════════════════════════════════════════════════════════

async def get_personalised_digest(topics: list[str], max_per_topic: int = 2) -> str:
    from app.config import settings
    try:
        from tavily import TavilyClient
        t = TavilyClient(api_key=settings.TAVILY_API_KEY)
    except Exception:
        return "❌ News service unavailable."

    all_stories = []
    for topic in topics[:5]:
        try:
            r = t.search(query=f"latest {topic} news today 2026",
                         search_depth="basic", max_results=max_per_topic+1)
            for item in r.get("results",[])[:max_per_topic]:
                all_stories.append({"topic":topic,"title":item.get("title",""),
                                     "content":item.get("content","")[:200]})
        except Exception as e:
            logger.error(f"Digest topic '{topic}': {e}")

    if not all_stories:
        return "❌ Could not fetch news digest right now."

    from app.agents.groq_agent import client as gc, settings as gs
    stories_text = "\n\n".join([f"[{s['topic'].upper()}] {s['title']}\n{s['content']}" for s in all_stories])
    prompt = f"""Create a morning news digest for topics: {', '.join(topics)}.

News:
{stories_text}

Format as Telegram message:
- Header: 📰 *Morning Digest — {now_ist().strftime('%d %b %Y')}*
- Group by topic with emoji headers
- Each story: 2 lines max
- End with a motivational one-liner"""

    try:
        resp = gc.chat.completions.create(
            model=gs.GROQ_MODEL,
            messages=[{"role":"user","content":prompt}],
            temperature=0.5, max_tokens=1000,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Digest format error: {e}")
        return "\n\n".join([f"*{s['topic']}*: {s['title']}" for s in all_stories])


def set_digest_preferences(db, user_id: int, topics: list[str],
                           hour: int = 8, update_time_only: bool = False) -> str:
    """
    Set or update digest preferences.
    If update_time_only=True, only the hour is changed (topics are preserved).
    """
    from app.models.database import User
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        return "User not found."

    if update_time_only:
        # Keep existing topics, just update hour
        existing_topics = [t.strip() for t in (user.news_topics or "").split(",") if t.strip()]
        if not existing_topics:
            return ("📰 You don't have any digest topics set yet.\n\n"
                    "First set topics: _Set daily digest for AI, crypto, finance at 8am_")
        user.digest_hour    = max(0, min(23, hour))
        user.digest_enabled = True
        db.commit()
        topics_str = ", ".join(existing_topics)
        return (f"📰 *Digest Time Updated!*\n\n"
                f"📌 *Topics:* {topics_str}\n"
                f"🕐 *New time:* {hour:02d}:00 IST\n\n"
                f"✅ Updated successfully!")
    else:
        user.news_topics    = ",".join(topics[:8])
        user.digest_hour    = max(0, min(23, hour))
        user.digest_enabled = True
        db.commit()
        return (f"📰 *News Digest Set!*\n\n"
                f"📌 *Topics:* {', '.join(topics)}\n"
                f"🕐 *Daily at:* {hour:02d}:00 IST\n\n"
                f"✅ You'll receive a personalised digest every morning!\n"
                f"_To change time: 'notify me at 9am' or 'change digest time to 7am'_")


def parse_digest_update_time(message: str) -> Optional[int]:
    """
    Detect if user is only updating digest time.
    Returns hour (int) if detected, None otherwise.
    Triggers: 'notify me at 11am', 'change time to 9am', 'update digest time'
    """
    msg = message.lower()
    time_only_patterns = [
        r'notify me(?:\s+daily)?(?:\s+at)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)',
        r'change(?:\s+digest)?(?:\s+time)?(?:\s+to)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)',
        r'update(?:\s+digest)?(?:\s+time)?(?:\s+to)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)',
        r'remind(?:\s+me)?(?:\s+daily)?(?:\s+at)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)',
        r'send(?:\s+digest)?(?:\s+at)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)',
        r'digest(?:\s+at)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)',
    ]
    for pat in time_only_patterns:
        m = re.search(pat, msg)
        if m:
            hour = int(m.group(1))
            ampm = m.group(3)
            if ampm == 'pm' and hour != 12:
                hour += 12
            elif ampm == 'am' and hour == 12:
                hour = 0
            return hour
    return None


# ══════════════════════════════════════════════════════════
# 8. SIP CALCULATOR — with inflation adjustment
# ══════════════════════════════════════════════════════════

def calculate_sip(monthly_amount: float, annual_rate: float, years: int,
                  inflation_rate: float = 0.0) -> dict:
    months       = years * 12
    monthly_rate = annual_rate / 100 / 12
    if monthly_rate == 0:
        maturity = monthly_amount * months
    else:
        maturity = monthly_amount * (((1 + monthly_rate)**months - 1) / monthly_rate) * (1 + monthly_rate)
    invested   = monthly_amount * months
    gains      = maturity - invested

    result = {
        "monthly_amount": monthly_amount,
        "annual_rate":    annual_rate,
        "years":          years,
        "months":         months,
        "invested":       invested,
        "maturity":       maturity,
        "gains":          gains,
        "returns_pct":    (gains / invested * 100) if invested > 0 else 0,
        "inflation_rate": inflation_rate,
    }

    if inflation_rate > 0:
        # Real value of maturity in today's money
        inflation_factor      = (1 + inflation_rate / 100) ** years
        result["real_value"]  = maturity / inflation_factor
        result["real_gains"]  = result["real_value"] - invested
        result["real_return"] = (result["real_gains"] / invested * 100) if invested > 0 else 0
        # Effective real rate of return
        result["real_rate"]   = ((1 + annual_rate/100) / (1 + inflation_rate/100) - 1) * 100

    return result


def calculate_lumpsum(amount: float, annual_rate: float, years: int,
                      inflation_rate: float = 0.0) -> dict:
    maturity = amount * ((1 + annual_rate / 100) ** years)
    gains    = maturity - amount
    result   = {
        "amount": amount, "annual_rate": annual_rate, "years": years,
        "maturity": maturity, "gains": gains,
        "returns_pct": (gains / amount * 100) if amount > 0 else 0,
        "inflation_rate": inflation_rate,
    }
    if inflation_rate > 0:
        inflation_factor     = (1 + inflation_rate / 100) ** years
        result["real_value"] = maturity / inflation_factor
        result["real_gains"] = result["real_value"] - amount
        result["real_return"]= (result["real_gains"] / amount * 100) if amount > 0 else 0
        result["real_rate"]  = ((1 + annual_rate/100) / (1 + inflation_rate/100) - 1) * 100
    return result


def parse_sip_message(message: str) -> Optional[dict]:
    msg        = message.lower()
    is_lumpsum = any(w in msg for w in ["lumpsum","lump sum","one time","onetime","lump-sum"])

    # Amount
    amount = None
    for pat in [
        r'(?:rs\.?|₹|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:lakh|l\b)',
        r'(?:rs\.?|₹|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:k\b)',
        r'(?:rs\.?|₹|inr)\s*(\d[\d,]*(?:\.\d+)?)',
        r'(\d[\d,]*(?:\.\d+)?)\s*(?:per month|/month|monthly)',
        r'\b(\d[\d,]{3,})\b',
    ]:
        m = re.search(pat, msg)
        if m:
            raw    = m.group(1).replace(",","")
            digits = re.sub(r'[^\d.]', '', raw)
            if not digits:
                continue
            try:
                val = float(digits)
                if 'lakh' in msg[max(0,m.start()-2):m.end()+6] or msg[m.end():m.end()+2].strip().startswith('l'):
                    val *= 100000
                elif msg[m.end():m.end()+2].strip().startswith('k'):
                    val *= 1000
                if val > 0:
                    amount = val
                    break
            except ValueError:
                continue

    # Rate
    rate = None
    m = re.search(r'(\d+(?:\.\d+)?)\s*%', msg)
    if m:
        rate = float(m.group(1))

    # Years
    years = None
    m = re.search(r'(\d+)\s*(?:year|yr)s?', msg)
    if m:
        years = int(m.group(1))
    if not years:
        m = re.search(r'(\d+)\s*month', msg)
        if m:
            years = max(1, round(int(m.group(1)) / 12))

    # Inflation rate
    inflation = 0.0
    m = re.search(r'inflation\s*(?:of|at|@|=)?\s*(\d+(?:\.\d+)?)\s*%', msg)
    if m:
        inflation = float(m.group(1))
    elif 'inflation' in msg and not m:
        inflation = 6.0  # default India inflation assumption

    if amount and rate and years:
        return {"amount": amount, "rate": rate, "years": years,
                "lumpsum": is_lumpsum, "inflation": inflation}
    return None


def format_sip_result(params: dict) -> str:
    inflation = params.get("inflation", 0.0)
    is_lumpsum = params.get("lumpsum", False)

    if is_lumpsum:
        r = calculate_lumpsum(params["amount"], params["rate"], params["years"], inflation)
        text = (
            f"📊 *Lumpsum Investment Calculator*\n\n"
            f"💰 *Investment:* ₹{r['amount']:,.0f}\n"
            f"📈 *Rate:* {r['annual_rate']}% p.a.\n"
            f"⏱ *Duration:* {r['years']} years\n"
        )
        if inflation > 0:
            text += f"📉 *Inflation:* {inflation}% p.a.\n"
        text += (
            f"\n─────────────────\n"
            f"💵 *Maturity Amount:* ₹{r['maturity']:,.0f}\n"
            f"📈 *Total Gains:* ₹{r['gains']:,.0f}\n"
            f"🚀 *Nominal Return:* {r['returns_pct']:.1f}%\n"
        )
        if inflation > 0 and "real_value" in r:
            text += (
                f"\n💡 *Inflation-Adjusted (Today's Value):*\n"
                f"💵 *Real Value:* ₹{r['real_value']:,.0f}\n"
                f"📉 *Real Gains:* ₹{r['real_gains']:,.0f}\n"
                f"📊 *Real Return:* {r['real_return']:.1f}%\n"
                f"📊 *Real Rate:* {r['real_rate']:.2f}% p.a.\n\n"
                f"_₹{r['maturity']:,.0f} in {r['years']} years = ₹{r['real_value']:,.0f} in today's money_"
            )
        text += "\n\n_⚠️ Indicative only. Actual returns may vary._"
        return text

    else:
        r = calculate_sip(params["amount"], params["rate"], params["years"], inflation)
        rates   = [6, 8, 12, 15, 18]
        comp    = []
        for rt in rates:
            cr     = calculate_sip(params["amount"], rt, params["years"])
            marker = " ◀" if rt == params["rate"] else ""
            comp.append(f"  {rt}% → ₹{cr['maturity']:,.0f}{marker}")

        text = (
            f"📊 *SIP Calculator*\n\n"
            f"💰 *Monthly SIP:* ₹{r['monthly_amount']:,.0f}\n"
            f"📈 *Rate:* {r['annual_rate']}% p.a.\n"
            f"⏱ *Duration:* {r['years']} years ({r['months']} months)\n"
        )
        if inflation > 0:
            text += f"📉 *Inflation:* {inflation}% p.a.\n"
        text += (
            f"\n─────────────────\n"
            f"💵 *Amount Invested:* ₹{r['invested']:,.0f}\n"
            f"🎯 *Maturity Amount:* ₹{r['maturity']:,.0f}\n"
            f"📈 *Wealth Gained:* ₹{r['gains']:,.0f}\n"
            f"🚀 *Total Return:* {r['returns_pct']:.1f}%\n"
        )
        if inflation > 0 and "real_value" in r:
            text += (
                f"\n💡 *Inflation-Adjusted (Today's Value):*\n"
                f"💵 *Real Value:* ₹{r['real_value']:,.0f}\n"
                f"📉 *Real Gains:* ₹{r['real_gains']:,.0f}\n"
                f"📊 *Real Return:* {r['real_return']:.1f}%\n"
                f"📊 *Real Rate:* {r['real_rate']:.2f}% p.a.\n\n"
                f"_₹{r['maturity']:,.0f} in {r['years']} years = ₹{r['real_value']:,.0f} in today's money_"
            )
        text += f"\n*Comparison at different rates:*\n" + "\n".join(comp)
        text += "\n\n_⚠️ Indicative only. Mutual fund returns are market-linked._"
        return text
