# app/utils/pdf_export.py
import os
import re
from datetime import datetime
from fpdf import FPDF
from loguru import logger

REPORTS_DIR = "data/reports"
os.makedirs(REPORTS_DIR, exist_ok=True)

# ─────────────────────────────────────────────
# TEXT CLEANING
# ─────────────────────────────────────────────
def _clean(text: str) -> str:
    """
    Strip Markdown formatting and replace all characters that fpdf2's
    built-in fonts (Helvetica/core PDF fonts) cannot render:
    - emojis, non-BMP Unicode
    - ₹ → Rs.
    - • → -
    - smart quotes → straight quotes
    - en/em dash → hyphen
    """
    # Markdown
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'\*(.*?)\*',     r'\1', text)
    text = re.sub(r'_(.*?)_',       r'\1', text)
    text = re.sub(r'`(.*?)`',       r'\1', text)
    text = re.sub(r'^#{1,3}\s*',    '',    text, flags=re.MULTILINE)

    # Special chars → ASCII equivalents
    replacements = {
        '₹': 'Rs.',
        '•': '-',
        '\u2022': '-',
        '\u2019': "'",
        '\u2018': "'",
        '\u201c': '"',
        '\u201d': '"',
        '\u2013': '-',
        '\u2014': '-',
        '\u2026': '...',
        '\u00a0': ' ',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)

    # Strip anything still outside latin-1 (covers emojis, etc.)
    text = text.encode('latin-1', errors='ignore').decode('latin-1')

    return text.strip()


def _classify_line(raw: str):
    """Return (kind, clean_text) where kind is h1/h2/h3/bullet/numbered/normal."""
    stripped = raw.strip()
    if not stripped:
        return 'blank', ''
    if stripped.startswith('### '):
        return 'h3', _clean(stripped[4:])
    if stripped.startswith('## '):
        return 'h2', _clean(stripped[3:])
    if stripped.startswith('# '):
        return 'h1', _clean(stripped[2:])
    if re.match(r'^[*•\-]\s+', stripped):
        return 'bullet', _clean(re.sub(r'^[*•\-]\s+', '', stripped))
    if re.match(r'^\d+\.\s+', stripped):
        return 'numbered', _clean(stripped)
    # Bold-only lines (e.g. **Section:**)
    if re.match(r'^\*\*.*\*\*$', stripped):
        return 'h3', _clean(stripped)
    return 'normal', _clean(stripped)


# ─────────────────────────────────────────────
# PDF BUILDER
# ─────────────────────────────────────────────
def text_to_pdf(content: str, title: str = "Report", user_name: str = "User") -> str:
    pdf = FPDF()
    pdf.set_margins(left=15, top=15, right=15)
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=20)

    page_w = pdf.w - pdf.l_margin - pdf.r_margin   # usable width

    # ── Header bar ────────────────────────────────────────
    pdf.set_fill_color(25, 55, 115)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 18)
    safe_title = _clean(title)
    pdf.cell(0, 14, safe_title, new_x="LMARGIN", new_y="NEXT", align="C", fill=True)

    # ── Sub-header ────────────────────────────────────────
    pdf.set_fill_color(230, 236, 250)
    pdf.set_text_color(60, 60, 90)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(
        0, 7,
        f"Generated for: {_clean(user_name)}   |   {datetime.now().strftime('%d %b %Y  %I:%M %p')}",
        new_x="LMARGIN", new_y="NEXT", align="C", fill=True,
    )
    pdf.ln(4)

    # ── Body ──────────────────────────────────────────────
    for raw_line in content.split("\n"):
        kind, text = _classify_line(raw_line)

        if kind == 'blank':
            pdf.ln(3)
            continue

        if kind == 'h1':
            pdf.set_font("Helvetica", "B", 16)
            pdf.set_text_color(15, 45, 110)
            pdf.multi_cell(page_w, 10, text, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)

        elif kind == 'h2':
            pdf.set_font("Helvetica", "B", 13)
            pdf.set_text_color(20, 70, 150)
            pdf.multi_cell(page_w, 9, text, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)

        elif kind == 'h3':
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_text_color(30, 90, 170)
            pdf.multi_cell(page_w, 8, text, new_x="LMARGIN", new_y="NEXT")

        elif kind == 'bullet':
            pdf.set_font("Helvetica", "", 11)
            pdf.set_text_color(30, 30, 30)
            # Indent + bullet
            pdf.set_x(pdf.l_margin + 4)
            pdf.multi_cell(page_w - 4, 7, f"- {text}", new_x="LMARGIN", new_y="NEXT")

        elif kind == 'numbered':
            pdf.set_font("Helvetica", "", 11)
            pdf.set_text_color(30, 30, 30)
            pdf.set_x(pdf.l_margin + 4)
            pdf.multi_cell(page_w - 4, 7, text, new_x="LMARGIN", new_y="NEXT")

        else:  # normal
            pdf.set_font("Helvetica", "", 11)
            pdf.set_text_color(30, 30, 30)
            pdf.multi_cell(page_w, 7, text, new_x="LMARGIN", new_y="NEXT")

    # ── Footer ────────────────────────────────────────────
    pdf.set_y(-18)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(160, 160, 160)
    pdf.cell(0, 8, "Generated by AssistBot  |  Telegram AI Assistant", align="C")

    # ── Save ──────────────────────────────────────────────
    safe = re.sub(r'[^\w\s-]', '', _clean(title))[:30].replace(" ", "_")
    filename = f"{safe}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    filepath = os.path.join(REPORTS_DIR, filename)
    try:
        pdf.output(filepath)
        logger.info(f"PDF saved: {filepath}  ({os.path.getsize(filepath):,} bytes)")
        return filepath
    except Exception as e:
        logger.error(f"PDF output error: {e}")
        raise
