# app/services/price_service.py
import re
import asyncio
import httpx
from datetime import datetime, timedelta
from typing import Optional
from bs4 import BeautifulSoup
from app.config import settings
from loguru import logger

AMAZON_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Referer": "https://www.amazon.in/",
    "DNT": "1",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

AMAZON_BASE = "https://www.amazon.in"


def _parse_inr(text: str) -> Optional[float]:
    patterns = [
        r'₹\s*([\d,]+(?:\.\d{1,2})?)',
        r'Rs\.?\s*([\d,]+(?:\.\d{1,2})?)',
        r'INR\s*([\d,]+(?:\.\d{1,2})?)',
    ]
    for p in patterns:
        m = re.search(p, text)
        if m:
            try:
                val = float(m.group(1).replace(",", ""))
                if val > 0:
                    return val
            except ValueError:
                continue
    return None


def _clean_amazon_url(url: str) -> str:
    m = re.search(r'(https?://(?:www\.)?amazon\.in/[^/]+/dp/[A-Z0-9]{10})', url)
    if m:
        return m.group(1)
    m = re.search(r'(https?://(?:www\.)?amazon\.in/dp/[A-Z0-9]{10})', url)
    if m:
        return m.group(1)
    return url.split("?")[0]


def _extract_price_from_soup(soup: BeautifulSoup) -> Optional[float]:
    selectors = [
        {"id": "apex-pricetopay-accessibility-label"},
        {"class": "priceToPay"},
        {"class": "apexPriceToPay"},
        {"class": "a-price-whole"},
        {"id": "priceblock_ourprice"},
        {"id": "priceblock_dealprice"},
        {"class": "a-price"},
    ]
    for sel in selectors:
        el = soup.find(attrs=sel)
        if el:
            text = el.get_text(" ", strip=True)
            price = _parse_inr(text)
            if price and price > 0:
                return price
    return _parse_inr(soup.get_text(" "))


async def search_amazon_product(product_name: str) -> list[dict]:
    query = product_name.replace(" ", "+")
    search_url = f"{AMAZON_BASE}/s?k={query}"
    results = []

    try:
        async with httpx.AsyncClient(headers=AMAZON_HEADERS, follow_redirects=True, timeout=20) as client:
            resp = await client.get(search_url)
            resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "lxml")
        cards = soup.select("div[data-component-type='s-search-result']")

        for card in cards[:8]:
            try:
                title_el = card.select_one("h2 a span") or card.select_one(".a-size-medium")
                title = title_el.get_text(strip=True) if title_el else ""
                if not title:
                    continue

                link_el = card.select_one("h2 a")
                href = link_el["href"] if link_el and link_el.get("href") else ""
                url = _clean_amazon_url(AMAZON_BASE + href) if href.startswith("/") else _clean_amazon_url(href)

                asin_m = re.search(r'/dp/([A-Z0-9]{10})', url)
                asin = asin_m.group(1) if asin_m else ""

                price_el = card.select_one(".a-price-whole")
                price_text = price_el.get_text(strip=True) if price_el else ""
                price = _parse_inr("₹" + price_text) if price_text else None

                if not price:
                    price_span = card.select_one(".a-price .a-offscreen")
                    if price_span:
                        price = _parse_inr(price_span.get_text())

                rating_el = card.select_one(".a-icon-alt")
                rating = rating_el.get_text(strip=True)[:5] if rating_el else "N/A"

                if title and url:
                    results.append({"title": title, "url": url, "asin": asin,
                                    "price": price, "rating": rating})
            except Exception:
                continue

        return results
    except Exception as e:
        logger.error(f"Amazon search error: {e}")
        return []


async def get_amazon_product_price(url: str) -> dict:
    clean_url = _clean_amazon_url(url)
    try:
        async with httpx.AsyncClient(headers=AMAZON_HEADERS, follow_redirects=True, timeout=20) as client:
            resp = await client.get(clean_url)
            resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "lxml")
        title_el = soup.find(id="productTitle")
        title = title_el.get_text(strip=True) if title_el else ""
        price = _extract_price_from_soup(soup)

        discount_el = soup.select_one(".savingPriceOverride") or soup.select_one(".apex-savings-percentage")
        discount_text = discount_el.get_text(strip=True) if discount_el else ""
        discount_m = re.search(r'(\d+)%', discount_text)
        discount = int(discount_m.group(1)) if discount_m else None

        avail_el = soup.find(id="availability")
        availability = avail_el.get_text(strip=True) if avail_el else "Unknown"

        return {
            "title": title, "url": clean_url, "price": price,
            "discount_pct": discount, "availability": availability,
            "checked_at": datetime.utcnow().isoformat(),
        }
    except Exception as e:
        logger.error(f"Amazon scrape error: {e}")
        return {"url": clean_url, "price": None, "error": str(e)}


async def compare_prices(product_name: str) -> str:
    results = await search_amazon_product(product_name)

    if not results:
        return await _tavily_price_fallback(product_name)

    priced = [r for r in results if r.get("price")]

    if not priced:
        lines = [f"🛒 *Amazon: {product_name}*\n",
                 "⚠️ Could not parse prices. Top results:\n"]
        for r in results[:4]:
            lines.append(f"📌 {r['title'][:55]}\n   🔗 {r['url']}\n")
        lines.append("💡 Tap a link to check the live price on Amazon.")
        return "\n".join(lines)

    priced_sorted = sorted(priced, key=lambda x: x["price"])
    best = priced_sorted[0]

    lines = [f"🛒 *Amazon.in — {product_name}*\n"]
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for i, r in enumerate(priced_sorted[:5]):
        medal = medals[i] if i < len(medals) else "📌"
        lines.append(f"{medal} *₹{r['price']:,.0f}* — {r['title'][:50]}")
        lines.append(f"   ⭐ {r['rating']} | 🔗 {r['url']}\n")

    lines.append(f"✅ *Best price:* ₹{best['price']:,.0f}")
    lines.append(f"🔗 {best['url']}")
    lines.append(f"\n💡 Want alerts? Say: _\"Alert me when below ₹{int(best['price'] * 0.9):,}\"_")
    return "\n".join(lines)


async def _tavily_price_fallback(product_name: str) -> str:
    try:
        from tavily import TavilyClient
        t = TavilyClient(api_key=settings.TAVILY_API_KEY)
        r = t.search(
            query=f"{product_name} price amazon.in site:amazon.in",
            search_depth="basic", max_results=5, include_answer=True,
        )
        answer = r.get("answer", "")
        results = r.get("results", [])
        lines = [f"🛒 *{product_name} — Amazon.in*\n"]
        if answer:
            lines.append(f"💬 {answer}\n")
        for item in results[:3]:
            if "amazon.in" in item.get("url", ""):
                price = _parse_inr(item.get("content", "") + item.get("title", ""))
                price_str = f"₹{price:,.0f}" if price else "See page"
                lines.append(f"📌 *{price_str}* — {item.get('title','')[:50]}")
                lines.append(f"   🔗 {item.get('url','')}\n")
        lines.append("💡 To track: _\"Track <product>, alert below ₹XXXXX\"_")
        return "\n".join(lines)
    except Exception as e:
        logger.error(f"Tavily fallback error: {e}")
        return (
            f"❌ Could not fetch prices for *{product_name}* right now.\n\n"
            f"Search manually: https://www.amazon.in/s?k={product_name.replace(' ', '+')}"
        )


def should_trigger_alert(alert_dict: dict, current_price: float) -> tuple[bool, str]:
    if not current_price:
        return False, "No price available"
    target = alert_dict.get("target_price")
    if target and current_price <= float(target):
        saved = float(target) - current_price
        return True, (
            f"🎯 Price dropped to ₹{current_price:,.0f} — "
            f"at or below your ₹{target:,.0f} target!\n"
            f"💰 You save ₹{saved:,.0f} vs your target!"
        )
    history = alert_dict.get("price_history", [])
    week_ago = datetime.utcnow() - timedelta(days=7)
    week_prices = []
    for entry in history:
        try:
            ts = datetime.fromisoformat(entry["ts"])
            if ts >= week_ago and entry.get("price"):
                week_prices.append(entry["price"])
        except Exception:
            continue
    week_prices.append(current_price)
    weekly_low = min(week_prices)
    if alert_dict.get("use_weekly_low") and len(week_prices) >= 3 and current_price <= weekly_low:
        return True, f"📉 ₹{current_price:,.0f} is the *lowest price this week*! Great time to buy."
    status = f"₹{current_price:,.0f}"
    if target:
        gap = current_price - float(target)
        status += f" (₹{gap:,.0f} above your ₹{target:,.0f} target)"
    return False, status
