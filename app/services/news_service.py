# app/services/news_service.py
from tavily import TavilyClient
from app.config import settings
from app.agents.groq_agent import generate_response
from loguru import logger

_tavily = None

def get_tavily():
    global _tavily
    if _tavily is None:
        _tavily = TavilyClient(api_key=settings.TAVILY_API_KEY)
    return _tavily


async def get_ai_news_summary(max_stories: int = 5) -> str:
    max_stories = max(1, min(max_stories, 10))   # clamp 1-10
    try:
        t = get_tavily()
        r = t.search(
            query="latest AI artificial intelligence news today 2026",
            search_depth="basic",
            max_results=max_stories + 2,          # fetch a few extra to filter dupes
            include_answer=True,
        )
        answer = r.get("answer", "")
        results = r.get("results", [])[:max_stories]

        context = "\n\n".join([
            f"**{item['title']}**\n{item.get('content', '')[:300]}"
            for item in results
        ])

        prompt = f"""Summarize EXACTLY {max_stories} AI news {'story' if max_stories == 1 else 'stories'} for a Telegram user.
Use emojis. Keep each story to 2-3 lines.
IMPORTANT: Return ONLY {max_stories} {'item' if max_stories == 1 else 'items'}, not more.

News data:
{context}

Format: 🤖 *Latest AI News* header, then {max_stories} numbered {'story' if max_stories == 1 else 'stories'}."""

        return generate_response(prompt, context=answer)
    except Exception as e:
        logger.error(f"AI news error: {e}")
        return "❌ Could not fetch AI news right now. Please try again."


async def get_market_news_summary() -> str:
    try:
        t = get_tavily()
        r = t.search(
            query="Indian stock market NSE BSE Nifty Sensex today news",
            search_depth="basic",
            max_results=6,
            include_answer=True,
        )
        answer = r.get("answer", "")
        results = r.get("results", [])

        context = "\n\n".join([
            f"**{item['title']}**\n{item.get('content', '')[:300]}"
            for item in results[:5]
        ])

        prompt = f"""Summarize Indian stock market news for a Telegram user.
Use emojis and bullet points. Include Nifty/Sensex trends if available.
Keep it concise — 5 key points max.

News data:
{context}"""

        return generate_response(prompt, context=answer)
    except Exception as e:
        logger.error(f"Market news error: {e}")
        return "❌ Could not fetch market news right now. Please try again."


async def get_stock_info(ticker: str) -> str:
    try:
        import yfinance as yf
        # Try .NS suffix for Indian stocks
        stock = yf.Ticker(f"{ticker}.NS")
        info = stock.info
        hist = stock.history(period="5d")

        if info.get("regularMarketPrice") or not hist.empty:
            price = info.get("regularMarketPrice") or (hist["Close"].iloc[-1] if not hist.empty else None)
            prev_close = info.get("regularMarketPreviousClose") or (hist["Close"].iloc[-2] if len(hist) > 1 else None)
            change = price - prev_close if price and prev_close else 0
            change_pct = (change / prev_close * 100) if prev_close else 0
            arrow = "📈" if change >= 0 else "📉"

            return (
                f"{arrow} *{ticker.upper()} (NSE)*\n\n"
                f"💰 *Price:* ₹{price:,.2f}\n"
                f"📊 *Change:* {'+' if change >= 0 else ''}{change:.2f} ({change_pct:+.2f}%)\n"
                f"📈 *52W High:* ₹{info.get('fiftyTwoWeekHigh', 'N/A')}\n"
                f"📉 *52W Low:* ₹{info.get('fiftyTwoWeekLow', 'N/A')}\n"
                f"🏢 *Company:* {info.get('longName', ticker)}\n"
                f"🏭 *Sector:* {info.get('sector', 'N/A')}"
            )
    except Exception:
        pass

    # Fallback: Tavily search
    try:
        t = get_tavily()
        r = t.search(query=f"{ticker} stock price NSE today India", max_results=3, include_answer=True)
        answer = r.get("answer", "")
        results = r.get("results", [])
        context = "\n".join([item.get("content", "")[:200] for item in results[:3]])
        if answer or context:
            return generate_response(
                f"What is the current price and status of {ticker} stock?",
                context=f"{answer}\n{context}"
            )
    except Exception as e:
        logger.error(f"Stock info error: {e}")

    return f"❌ Could not fetch stock data for *{ticker}* right now."


async def get_market_overview() -> str:
    try:
        import yfinance as yf
        indices = {
            "^NSEI": "NIFTY 50",
            "^BSESN": "SENSEX",
            "^NSEBANK": "BANK NIFTY",
        }
        lines = ["📊 *Indian Market Overview*\n"]
        for symbol, name in indices.items():
            try:
                t = yf.Ticker(symbol)
                hist = t.history(period="2d")
                if not hist.empty and len(hist) >= 2:
                    price = hist["Close"].iloc[-1]
                    prev = hist["Close"].iloc[-2]
                    change = price - prev
                    pct = change / prev * 100
                    arrow = "📈" if change >= 0 else "📉"
                    lines.append(f"{arrow} *{name}:* {price:,.2f} ({pct:+.2f}%)")
            except Exception:
                pass

        if len(lines) == 1:
            return await get_market_news_summary()

        lines.append("\n_Prices may be delayed. Not financial advice._")
        return "\n".join(lines)
    except Exception as e:
        logger.error(f"Market overview error: {e}")
        return await get_market_news_summary()


async def search_news(query: str) -> str:
    try:
        t = get_tavily()
        r = t.search(query=query, search_depth="basic", max_results=5, include_answer=True)
        answer = r.get("answer", "")
        results = r.get("results", [])
        context = "\n\n".join([
            f"**{item['title']}**\n{item.get('content', '')[:300]}"
            for item in results[:4]
        ])
        return generate_response(f"Summarize news about: {query}", context=f"{answer}\n{context}")
    except Exception as e:
        logger.error(f"News search error: {e}")
        return f"❌ Could not search news for '{query}' right now."
