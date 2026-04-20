# app/services/document_service.py
# ============================================================
# Document Analysis Service
# Handles PDF and Image uploads with:
# - Auto-summary on upload
# - Main logic / tech stack extraction
# - Persistent Q&A memory per document
# ============================================================

import os
import re
import asyncio
import aiofiles
from pathlib import Path
from loguru import logger

UPLOAD_DIR = "data/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)


# ─────────────────────────────────────────────
# TEXT EXTRACTION
# ─────────────────────────────────────────────
def extract_text_from_pdf(filepath: str) -> str:
    """Extract all text from a PDF file."""
    try:
        import pdfplumber
        text_parts = []
        with pdfplumber.open(filepath) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
        full = "\n\n".join(text_parts)
        logger.info(f"PDF extracted: {len(full)} chars from {filepath}")
        return full
    except ImportError:
        pass
    except Exception as e:
        logger.error(f"pdfplumber error: {e}")

    # Fallback: PyPDF2
    try:
        import PyPDF2
        text_parts = []
        with open(filepath, "rb") as f:
            reader = PyPDF2.PdfReader(f)
            for page in reader.pages:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
        return "\n\n".join(text_parts)
    except Exception as e:
        logger.error(f"PyPDF2 fallback error: {e}")
        return ""


def extract_text_from_image(filepath: str) -> str:
    """OCR text from an image."""
    try:
        from PIL import Image
        import pytesseract
        img = Image.open(filepath)
        text = pytesseract.image_to_string(img)
        logger.info(f"OCR extracted: {len(text)} chars")
        return text
    except ImportError:
        logger.warning("pytesseract/Pillow not installed — using vision model")
        return ""
    except Exception as e:
        logger.error(f"OCR error: {e}")
        return ""


# ─────────────────────────────────────────────
# ANALYSIS VIA GROQ
# ─────────────────────────────────────────────
def _truncate(text: str, max_chars: int = 12000) -> str:
    """Truncate text to fit in LLM context, keeping start and end."""
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return text[:half] + "\n\n...[content truncated]...\n\n" + text[-half:]


def analyze_document(text: str, filename: str, file_type: str = "document") -> dict:
    """
    Full initial analysis of a document.
    Returns dict with: summary, main_logic, tech_stack, key_points, qa_ready
    """
    from app.agents.groq_agent import client, settings
    truncated = _truncate(text, 12000)

    prompt = f"""You are analyzing a {file_type} named "{filename}".

Document content:
---
{truncated}
---

Provide a structured analysis in this EXACT format (use these exact headers):

## SUMMARY
[2-3 sentence overview of what this document is about]

## MAIN LOGIC & GOAL
[What is the core idea, objective, or argument of this document? 3-5 bullet points]

## TECH STACK / METHODS
[What technologies, tools, frameworks, algorithms, or methodologies are mentioned or used? List them. If none, write "Not applicable"]

## KEY FINDINGS / HIGHLIGHTS
[3-5 most important points, results, or takeaways]

## SUGGESTED QUESTIONS
[List 5 good questions a reader might ask about this document]

Be specific and accurate. Base everything strictly on the document content."""

    try:
        from groq import Groq
        groq_client = Groq(api_key=settings.GROQ_API_KEY)
        resp = groq_client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2000,
        )
        analysis = resp.choices[0].message.content.strip()
        logger.info(f"Document analyzed: {filename}")
        return {
            "analysis": analysis,
            "text": text,
            "filename": filename,
            "file_type": file_type,
            "char_count": len(text),
        }
    except Exception as e:
        logger.error(f"Document analysis error: {e}")
        return {
            "analysis": f"Could not analyze document: {str(e)}",
            "text": text,
            "filename": filename,
            "file_type": file_type,
            "char_count": len(text),
        }


def answer_document_question(question: str, doc_text: str, filename: str, chat_history: list = None) -> str:
    """Answer a user question about a specific document using its content."""
    from app.agents.groq_agent import client, settings
    from groq import Groq

    truncated = _truncate(doc_text, 10000)

    messages = [
        {
            "role": "system",
            "content": (
                f"You are a document expert analyzing '{filename}'. "
                "Answer questions STRICTLY based on the document content provided. "
                "If the answer is not in the document, say so clearly. "
                "Be precise and cite specific parts of the document when possible."
            ),
        }
    ]

    # Add recent Q&A history for context
    if chat_history:
        for turn in chat_history[-6:]:
            messages.append({"role": turn["role"], "content": turn["content"]})

    messages.append({
        "role": "user",
        "content": f"""Document content:
---
{truncated}
---

Question: {question}

Answer based only on the document above."""
    })

    try:
        groq_client = Groq(api_key=settings.GROQ_API_KEY)
        resp = groq_client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=messages,
            temperature=0.3,
            max_tokens=1000,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Document Q&A error: {e}")
        return "Sorry, I could not answer that question right now."


def format_analysis_message(analysis_dict: dict) -> str:
    """Format the analysis for Telegram display."""
    filename = analysis_dict.get("filename", "Document")
    analysis = analysis_dict.get("analysis", "")
    char_count = analysis_dict.get("char_count", 0)
    pages_est = max(1, char_count // 2000)

    header = (
        f"📄 *Document Loaded: {filename}*\n"
        f"📊 ~{pages_est} page(s) | {char_count:,} characters\n\n"
    )

    return header + analysis + (
        "\n\n─────────────────────────────\n"
        "💬 *You can now ask me anything about this document!*\n"
        "Examples:\n"
        "• _Explain the methodology_\n"
        "• _What are the main conclusions?_\n"
        "• _Summarise section 3_\n"
        "• _What problem does this solve?_"
    )
