# app/services/arxiv_service.py
import os
import re
import httpx
import xml.etree.ElementTree as ET
from datetime import datetime
from loguru import logger

ARXIV_API      = "https://export.arxiv.org/api/query"
ARXIV_PDF_BASE = "https://arxiv.org/pdf"
DOWNLOAD_DIR   = "data/arxiv_papers"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

NS = {"atom": "http://www.w3.org/2005/Atom"}


# ─────────────────────────────────────────────
# XML PARSER
# ─────────────────────────────────────────────
def _parse_entry(entry: ET.Element) -> dict:
    def txt(tag):
        el = entry.find(tag, NS)
        return el.text.strip() if el is not None and el.text else ""

    authors = [
        a.find("atom:name", NS).text.strip()
        for a in entry.findall("atom:author", NS)
        if a.find("atom:name", NS) is not None
    ]
    raw_id   = txt("atom:id")
    arxiv_id = raw_id.split("/abs/")[-1].split("v")[0].strip()
    abstract = re.sub(r"\s+", " ", txt("atom:summary")).strip()
    title    = re.sub(r"\s+", " ", txt("atom:title")).strip()

    # Skip withdrawn / empty entries
    if "withdrawn" in title.lower() or not arxiv_id:
        return None

    return {
        "arxiv_id":       arxiv_id,
        "title":          title,
        "authors":        authors[:5],
        "abstract_short": abstract[:350] + ("..." if len(abstract) > 350 else ""),
        "published":      txt("atom:published")[:10],
        "pdf_url":        f"{ARXIV_PDF_BASE}/{arxiv_id}.pdf",
        "abs_url":        f"https://arxiv.org/abs/{arxiv_id}",
    }


async def _fetch_arxiv(params: dict) -> list[dict]:
    """Raw ArXiv API call → list of parsed entries (withdrawn filtered out)."""
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            resp = await client.get(ARXIV_API, params=params)
            resp.raise_for_status()
        root    = ET.fromstring(resp.text)
        entries = root.findall("atom:entry", NS)
        results = []
        for e in entries:
            parsed = _parse_entry(e)
            if parsed:
                results.append(parsed)
        return results
    except Exception as e:
        logger.error(f"ArXiv fetch error: {e}")
        return []


# ─────────────────────────────────────────────
# EXACT TITLE SEARCH  (for well-known papers)
# ─────────────────────────────────────────────
async def search_exact_title(title: str) -> list[dict]:
    """Try ti: search with the exact title string."""
    clean = re.sub(r'[^\w\s]', ' ', title).strip()
    return await _fetch_arxiv({
        "search_query": f'ti:"{clean}"',
        "sortBy":       "relevance",
        "max_results":  5,
    })


# ─────────────────────────────────────────────
# GENERAL KEYWORD SEARCH
# ─────────────────────────────────────────────
async def search_papers(query: str, max_results: int = 10) -> list[dict]:
    """
    Search ArXiv by keyword.  Fetches 2× requested so we can filter
    withdrawn entries and still return the right count.
    """
    fetch_n = max_results * 2 + 5   # over-fetch to cover filtered entries

    # Build a clean query — strip fluff like "top 5 papers on"
    clean_query = re.sub(
        r'\b(top|best|give me|find|search|papers?|articles?|on|about|in|for|domain|field)\b',
        ' ', query, flags=re.IGNORECASE
    ).strip()
    clean_query = re.sub(r'\s+', ' ', clean_query).strip()
    if not clean_query:
        clean_query = query

    results = await _fetch_arxiv({
        "search_query": f"all:{clean_query}",
        "sortBy":       "relevance",
        "sortOrder":    "descending",
        "max_results":  fetch_n,
    })

    # Return exactly what was asked for
    return results[:max_results]


# ─────────────────────────────────────────────
# SMART SEARCH  (used by message_processor)
# ─────────────────────────────────────────────
async def smart_search(query: str, max_results: int = 10) -> list[dict]:
    """
    1. Try exact title match first.
    2. Fall back to keyword search.
    Always returns at most max_results entries.
    """
    # Try exact title first
    exact = await search_exact_title(query)
    if exact:
        return exact[:max_results]

    # Fall back to keyword search
    return await search_papers(query, max_results=max_results)


# ─────────────────────────────────────────────
# FORMAT PAPER LIST
# ─────────────────────────────────────────────
def format_paper_list(papers: list[dict], query: str, max_results: int = 10) -> str:
    if not papers:
        return (
            f"❌ No papers found for: *{query}*\n\n"
            "Try rephrasing — e.g. _\"papers on neural networks\"_"
        )

    # Respect the count the user asked for
    papers = papers[:max_results]

    lines = [f"📄 *Research Papers: \"{query}\"*\n"]
    for i, p in enumerate(papers, 1):
        authors_str = ", ".join(p["authors"][:3])
        if len(p["authors"]) > 3:
            authors_str += " et al."
        lines.append(f"*{i}.* {p['title']}")
        lines.append(f"   👤 {authors_str}")
        lines.append(f"   📅 {p['published']}")
        lines.append("")

    lines.append("💡 Type the *number* to download that paper as PDF.")
    lines.append("Example: _\"Download 2\"_")
    return "\n".join(lines)


# ─────────────────────────────────────────────
# DOWNLOAD PAPER
# ─────────────────────────────────────────────
async def download_paper_to_file(arxiv_id: str, title: str = "") -> str | None:
    safe = re.sub(r'[^\w\s-]', '', title)[:50].strip().replace(" ", "_")
    filename = f"{arxiv_id}_{safe}.pdf" if safe else f"{arxiv_id}.pdf"
    filepath = os.path.join(DOWNLOAD_DIR, filename)

    if os.path.exists(filepath) and os.path.getsize(filepath) > 5000:
        logger.info(f"Returning cached paper: {filepath}")
        return filepath

    pdf_url = f"{ARXIV_PDF_BASE}/{arxiv_id}.pdf"
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            resp = await client.get(pdf_url)
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "")
            if "pdf" not in content_type and len(resp.content) < 5000:
                logger.warning(f"Response does not look like a PDF for {arxiv_id}")
                return None
            with open(filepath, "wb") as f:
                f.write(resp.content)
        logger.info(f"Downloaded: {filepath} ({os.path.getsize(filepath):,} bytes)")
        return filepath
    except Exception as e:
        logger.error(f"Download error {arxiv_id}: {e}")
        return None


# ─────────────────────────────────────────────
# FORMAT SINGLE PAPER DETAIL
# ─────────────────────────────────────────────
def format_paper_detail(paper: dict) -> str:
    authors_str = ", ".join(paper["authors"])
    return (
        f"📄 *{paper['title']}*\n\n"
        f"👤 *Authors:* {authors_str}\n"
        f"📅 *Published:* {paper['published']}\n\n"
        f"📝 *Abstract:*\n{paper['abstract_short']}\n\n"
        f"🔗 ArXiv: {paper['abs_url']}\n\n"
        f"_Sending PDF..._"
    )
