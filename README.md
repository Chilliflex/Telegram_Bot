# 🤖 AssistBot — Telegram AI Daily Assistant

A full-featured AI assistant on Telegram with expense tracking, Amazon price alerts, research paper downloads, investment guidance, live market data, and AI news — all powered by Groq (Llama 4) and Tavily.

---

## 📁 Project Structure

```
telegram_bot/
│
├── main.py                        # ← Start the bot here
├── setup.py                       # ← One-time setup
├── requirements.txt
├── .env                           # ← Your API keys
│
├── app/
│   ├── config.py                  # Centralised settings
│   ├── agents/
│   │   └── groq_agent.py          # Groq LLM: intent detection + responses
│   ├── handlers/
│   │   └── telegram_handler.py    # All Telegram commands & callbacks
│   ├── models/
│   │   └── database.py            # SQLAlchemy ORM (SQLite)
│   ├── services/
│   │   ├── message_processor.py   # Core router: intent → service
│   │   ├── expense_service.py     # Expense tracking & analysis
│   │   ├── price_service.py       # Amazon.in scraper + alerts
│   │   ├── arxiv_service.py       # ArXiv paper search & download
│   │   ├── news_service.py        # Market news + AI news + stocks
│   │   └── report_service.py      # Weekly report generator
│   └── utils/
│       ├── scheduler.py           # APScheduler: price checks + weekly reports
│       └── pdf_export.py          # Convert any response to PDF
│
├── data/
│   ├── bot.db                     # SQLite database (auto-created)
│   ├── arxiv_papers/              # Downloaded research PDFs
│   ├── reports/                   # Exported PDF reports
│   └── uploads/                   # User uploaded files
│
└── logs/
    └── bot.log
```

---

## ⚡ Quick Start

### 1. Set up virtual environment
```bash
py -3.10 -m venv venv
venv\Scripts\activate       # Windows
# source venv/bin/activate  # Mac/Linux
```

### 2. Run setup
```bash
python setup.py
```

### 3. Configure `.env`
The `.env` is already pre-filled. Edit if needed:
```env
TELEGRAM_BOT_TOKEN=your_token
GROQ_API_KEY=your_key
TAVILY_API_KEY=your_key
```

### 4. Start the bot
```bash
python main.py
```

---

## 🎯 Features & How to Use

### 💰 Expense Tracker
Log expenses in natural language. Bot auto-categorizes and gives tips.

| You say | Bot does |
|---|---|
| `Spent ₹500 on lunch` | Logs as Food expense |
| `₹2000 personal expense` | Logs as Personal |
| `Add ₹1200 for groceries` | Logs as Food |
| `What's my total this month?` | Shows full summary + analysis |
| `Set budget ₹30000` | Sets monthly budget |
| `Show expenses this week` | 7-day breakdown |

**Multiple expenses in one message:**
> "I spent ₹4000 on meals and ₹2000 personal today"
> → Bot logs both expenses separately

---

### 🛒 Price Tracker (Amazon.in)

| You say | Bot does |
|---|---|
| `Check iPhone 15 price` | Shows top 5 prices on Amazon |
| `Track boAt earphones, alert below ₹2000` | Creates alert, notifies when price drops |
| `Track Samsung TV weekly low` | Alerts when price hits weekly minimum |
| `Show my alerts` | Lists all active alerts |
| Paste Amazon URL | Gets exact real-time price |

Alerts are checked **every 60 minutes** automatically.

---

### 📄 Research Papers (ArXiv)

| You say | Bot does |
|---|---|
| `Top 5 papers on transformers` | Shows numbered list |
| `Find papers about LLM fine tuning` | Searches ArXiv |
| `Who wrote Attention is All You Need?` | Searches & shows details |
| `Download 3` | Downloads paper #3 as PDF in chat |
| `Download the paper` | Downloads the last paper discussed |

**Context memory:** After seeing a paper list, just say `Download 2` — bot remembers.

---

### 💼 Investment Guide

| You say | Bot does |
|---|---|
| `I have ₹10000/month, how to invest?` | Full allocation plan |
| `Best SIP for 5 years, low risk` | Safe SIP recommendations |
| `I have ₹5 lakh lumpsum, medium risk` | Lumpsum strategy |
| `Difference between index fund and FD` | Clear explanation |

---

### 📊 Market & Stocks

| You say | Bot does |
|---|---|
| `TCS stock price` | Live NSE price + change |
| `How is Reliance doing?` | Stock info + trend |
| `Market overview` | Nifty, Sensex, Bank Nifty |
| `Latest market news` | Top stories from web |

---

### 🤖 AI News

| You say | Bot does |
|---|---|
| `Latest AI news` | Top 5 AI stories today |
| `What's new in AI?` | Summarized AI updates |

---

### 📋 Weekly Report

Use `/report` or say `Give me weekly report`.

Bot sends **separate messages** for each service:
1. 💰 Expense Summary + AI Analysis
2. 🛒 Price Alert Status
3. 📊 Activity Summary (which features you used)
4. 💼 Investment Tip of the Week

---

### 📄 PDF Export

After any response, say `Export as PDF` or `Give me this as PDF`.
Bot sends you a beautifully formatted PDF document.

---

## 🔑 Environment Variables

```env
# Required
TELEGRAM_BOT_TOKEN=...
GROQ_API_KEY=...
TAVILY_API_KEY=...

# Optional (defaults work fine)
GROQ_MODEL=meta-llama/llama-4-scout-17b-16e-instruct
DATABASE_URL=sqlite:///./data/bot.db
PRICE_CHECK_INTERVAL_MINUTES=60
WEEKLY_REPORT_DAY=monday
WEEKLY_REPORT_HOUR=9
```

---

## 🧠 Context Memory

The bot remembers the last 10 messages per conversation:

- Ask "Who wrote Attention is All You Need?" → bot gives the answer
- Then say "Download that paper" → bot downloads it without you repeating the name
- Ask "Track Samsung S24" → bot finds current price
- Then say "Alert me when it drops 10%" → bot creates the alert

---

## ⚙️ Scheduler

| Job | Frequency |
|---|---|
| Price alert check | Every 60 minutes |
| Weekly reports | Monday 9:00 AM |

---

## 📦 Dependencies

- `python-telegram-bot` — Telegram integration
- `groq` — Llama 4 AI model
- `tavily-python` — Web search & news
- `beautifulsoup4` + `httpx` — Amazon scraping
- `yfinance` — Stock market data
- `fpdf2` — PDF generation
- `apscheduler` — Background jobs
- `sqlalchemy` — Database ORM
