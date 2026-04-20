# app/handlers/telegram_handler.py
import os
import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest
from app.config import settings
from loguru import logger

UPLOAD_DIR = "data/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs("data/voice", exist_ok=True)


def _get_db():
    import app.models.database as db_module
    if db_module.SessionLocal is None:
        raise RuntimeError("Database not initialised")
    return db_module.SessionLocal()


def build_application() -> Application:
    app = Application.builder().token(settings.TELEGRAM_BOT_TOKEN).build()
    _register_handlers(app)
    return app


def _register_handlers(app: Application):
    app.add_handler(CommandHandler("start",     cmd_start))
    app.add_handler(CommandHandler("help",      cmd_help))
    app.add_handler(CommandHandler("expenses",  cmd_expenses))
    app.add_handler(CommandHandler("chart",     cmd_chart))
    app.add_handler(CommandHandler("market",    cmd_market))
    app.add_handler(CommandHandler("ai",        cmd_ai_news))
    app.add_handler(CommandHandler("invest",    cmd_invest))
    app.add_handler(CommandHandler("sip",       cmd_sip))
    app.add_handler(CommandHandler("report",    cmd_report))
    app.add_handler(CommandHandler("alerts",    cmd_alerts))
    app.add_handler(CommandHandler("papers",    cmd_papers))
    app.add_handler(CommandHandler("reminders", cmd_reminders))
    app.add_handler(CommandHandler("convert",   cmd_convert))
    app.add_handler(CommandHandler("split",     cmd_split))
    app.add_handler(CommandHandler("digest",    cmd_digest))
    # File and voice handlers
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(handle_callback))


# ─────────────────────────────────────────────
# /start
# ─────────────────────────────────────────────
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("💰 Expenses",       callback_data="menu_expense"),
         InlineKeyboardButton("🛒 Price Tracker",  callback_data="menu_price")],
        [InlineKeyboardButton("📄 Research Papers",callback_data="menu_research"),
         InlineKeyboardButton("💼 Investment",     callback_data="menu_invest")],
        [InlineKeyboardButton("📊 Market & Stocks",callback_data="menu_market"),
         InlineKeyboardButton("🤖 AI News",        callback_data="menu_ai_news")],
        [InlineKeyboardButton("📊 SIP Calculator", callback_data="menu_sip"),
         InlineKeyboardButton("💱 Currency",       callback_data="menu_currency")],
        [InlineKeyboardButton("📅 Reminders",      callback_data="menu_reminders"),
         InlineKeyboardButton("🤝 Split Bill",     callback_data="menu_split")],
        [InlineKeyboardButton("📰 News Digest",    callback_data="menu_digest"),
         InlineKeyboardButton("📋 Weekly Report",  callback_data="menu_report")],
        [InlineKeyboardButton("❓ Help",            callback_data="menu_help")],
    ]
    name = update.effective_user.first_name or "there"
    await update.message.reply_text(
        f"👋 *Hello {name}! I'm AssistBot — your AI Daily Assistant.*\n\n"
        "💰 Expense Tracker + Charts\n"
        "🛒 Amazon Price Tracker & Alerts\n"
        "📄 Research Papers (ArXiv)\n"
        "💼 Investment Guide\n"
        "📊 SIP / Lumpsum Calculator\n"
        "💱 Currency Converter\n"
        "📅 Smart Reminders\n"
        "🤝 Bill Splitter\n"
        "📰 Personalised News Digest\n"
        "📎 PDF & Image Analysis + Q&A\n"
        "🎤 Voice Message Support\n\n"
        "💡 Chat naturally or tap a button!\n"
        "_Try: 'Spent 500 on lunch' or send a voice note_",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


# ─────────────────────────────────────────────
# /help
# ─────────────────────────────────────────────
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "🤖 *AssistBot — Complete Guide*\n\n"
        "*💰 Expenses:*\n"
        "`Spent 250 on lunch` | `Show expenses` | `Expense chart`\n\n"
        "*🛒 Price Tracker:*\n"
        "`Check iPhone 15 price` | `Track boAt, alert below 2000`\n\n"
        "*📄 Papers:* `Top 5 papers on BERT` | `Download 3`\n\n"
        "*💼 Investment:* `10000/month, 5 years, aggressive`\n\n"
        "*📊 SIP Calc:*\n"
        "`invest 5000/month at 12% for 10 years`\n"
        "`1 lakh lumpsum at 15% for 5 years`\n\n"
        "*💱 Currency:*\n"
        "`Convert 500 USD to INR` | `100 euros in rupees`\n\n"
        "*📅 Reminders:*\n"
        "`Remind me to check TCS tomorrow at 9am`\n"
        "`Remind me to pay bill in 2 hours`\n\n"
        "*🤝 Split:*\n"
        "`Split 1200 pizza 4 ways`\n"
        "`Split 3000 dinner between Alice, Bob, Charlie`\n\n"
        "*📰 News Digest:*\n"
        "`Set daily digest for AI, crypto, finance at 8am`\n\n"
        "*📎 File Analysis:* Upload any PDF or image!\n"
        "*🎤 Voice:* Send a voice note — I'll understand it!\n\n"
        "*Commands:*\n"
        "/expenses /chart /market /ai /invest /sip\n"
        "/report /alerts /papers /reminders /convert /split /digest"
    )
    await update.message.reply_text(help_text, parse_mode=ParseMode.MARKDOWN)


# ─────────────────────────────────────────────
# QUICK COMMANDS
# ─────────────────────────────────────────────
async def cmd_expenses(u, c):  await _process_and_reply(u, "Show my expense summary for this month")
async def cmd_chart(u, c):     await _process_and_reply(u, "Show expense chart for this month")
async def cmd_market(u, c):    await _process_and_reply(u, "Show market overview today")
async def cmd_ai_news(u, c):   await _process_and_reply(u, "Latest AI news today")
async def cmd_invest(u, c):    await _process_and_reply(u, "Give me investment guidance")
async def cmd_sip(u, c):       await _process_and_reply(u, "How does SIP calculator work?")
async def cmd_report(u, c):    await _process_and_reply(u, "Generate my weekly report")
async def cmd_alerts(u, c):    await _process_and_reply(u, "Show my active price alerts")
async def cmd_reminders(u, c): await _process_and_reply(u, "Show my upcoming reminders")
async def cmd_convert(u, c):   await _process_and_reply(u, "How to convert currency?")
async def cmd_split(u, c):     await _process_and_reply(u, "How to split a bill?")
async def cmd_digest(u, c):    await _process_and_reply(u, "How to set up personalised news digest?")

async def cmd_papers(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if c.args:
        await _process_and_reply(u, f"Search research papers about {' '.join(c.args)}")
    else:
        await u.message.reply_text("📄 Usage: `/papers <topic>`", parse_mode=ParseMode.MARKDOWN)


# ─────────────────────────────────────────────
# VOICE HANDLER
# ─────────────────────────────────────────────
async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Transcribe voice/audio message then process as text."""
    await update.effective_chat.send_action("typing")
    msg = await update.message.reply_text("🎤 _Transcribing your voice message..._", parse_mode=ParseMode.MARKDOWN)

    try:
        voice = update.message.voice or update.message.audio
        file  = await voice.get_file()
        ext   = ".ogg" if update.message.voice else ".mp3"
        path  = f"data/voice/voice_{voice.file_unique_id}{ext}"
        await file.download_to_drive(path)

        from app.services.extras_service import transcribe_voice
        text = await transcribe_voice(path)

        if not text:
            await msg.edit_text("❌ Could not transcribe voice message. Please speak clearly or type instead.")
            return

        await msg.edit_text(f"🎤 *Heard:* _{text}_", parse_mode=ParseMode.MARKDOWN)
        await asyncio.sleep(0.5)
        # Process as if user typed it
        await _process_and_reply(update, text)

        # Clean up audio file
        try:
            os.remove(path)
        except Exception:
            pass

    except Exception as e:
        logger.exception(f"Voice handler error: {e}")
        await msg.edit_text("❌ Voice processing failed. Please try again or type your message.")


# ─────────────────────────────────────────────
# FILE UPLOAD HANDLERS
# ─────────────────────────────────────────────
async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_chat.send_action("upload_document")
    # Check caption for bill scan hint
    caption = (update.message.caption or "").lower()
    photo = update.message.photo[-1]
    file  = await photo.get_file()
    filename = f"image_{photo.file_unique_id}.jpg"
    filepath = os.path.join(UPLOAD_DIR, filename)
    await file.download_to_drive(filepath)

    if any(w in caption for w in ["bill", "receipt", "invoice", "scan"]):
        await _handle_bill_scan(update, filepath)
    else:
        await _handle_uploaded_file(update, filepath, filename, "image")


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    doc      = update.message.document
    filename = doc.file_name or f"document_{doc.file_unique_id}"
    ext      = os.path.splitext(filename)[1].lower()
    allowed  = {'.pdf', '.jpg', '.jpeg', '.png', '.gif', '.webp', '.txt'}
    if ext not in allowed:
        await update.message.reply_text(
            f"⚠️ Supported: PDF, images, text files.\nReceived: `{filename}`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    await update.effective_chat.send_action("upload_document")
    file     = await doc.get_file()
    filepath = os.path.join(UPLOAD_DIR, filename)
    await file.download_to_drive(filepath)
    caption  = (update.message.caption or "").lower()
    file_type = "pdf" if ext == ".pdf" else ("image" if ext in {'.jpg','.jpeg','.png','.gif','.webp'} else "text")

    if any(w in caption for w in ["bill", "receipt", "invoice", "scan"]):
        await _handle_bill_scan(update, filepath)
    else:
        await _handle_uploaded_file(update, filepath, filename, file_type)


async def _handle_bill_scan(update: Update, filepath: str):
    """Handle bill/receipt scanning and auto-log expenses."""
    platform_id = str(update.effective_user.id)
    msg = await update.message.reply_text("🧾 _Scanning bill..._", parse_mode=ParseMode.MARKDOWN)
    try:
        from groq import Groq
        from app.config import settings
        from app.services.extras_service import scan_bill, format_bill_result
        import app.services.message_processor as mp

        groq_client = Groq(api_key=settings.GROQ_API_KEY)
        bill = await scan_bill(filepath, groq_client, settings.GROQ_MODEL)
        result_text = format_bill_result(bill)

        # Store bill data in session for potential auto-log
        session = mp._session(platform_id)
        session["last_bill"] = bill
        session["last_response"] = result_text
        session["last_intent"]   = "bill_scan"

        await msg.delete()
        await _safe_send(update.message, result_text)

        # Auto-log button
        if bill.get("total"):
            keyboard = [[
                InlineKeyboardButton("✅ Log as Expense", callback_data=f"bill_log_{bill['total']}"),
                InlineKeyboardButton("❌ Skip",           callback_data="bill_skip"),
            ]]
            await update.message.reply_text(
                f"📝 Log ₹{float(bill['total']):,.2f} as an expense?",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
    except Exception as e:
        logger.exception(f"Bill scan error: {e}")
        await msg.edit_text("❌ Could not scan bill. Try a clearer image.")


async def _handle_uploaded_file(update: Update, filepath: str, filename: str, file_type: str):
    platform_id = str(update.effective_user.id)
    msg = await update.message.reply_text(
        f"📎 *Received:* `{filename}`\n⏳ Analysing...",
        parse_mode=ParseMode.MARKDOWN,
    )
    try:
        from app.services.document_service import (
            extract_text_from_pdf, extract_text_from_image,
            analyze_document, format_analysis_message
        )
        await update.effective_chat.send_action("typing")
        if file_type == "pdf":
            text = extract_text_from_pdf(filepath)
        elif file_type == "image":
            text = extract_text_from_image(filepath)
        else:
            with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()

        if not text or len(text.strip()) < 50:
            await msg.edit_text(
                f"⚠️ Could not extract text from `{filename}`.\n"
                "Ensure text is clear and readable.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        analysis_dict = analyze_document(text, filename, file_type)
        import app.services.message_processor as mp
        session = mp._session(platform_id)
        session["active_document"] = {
            "filename": filename, "filepath": filepath,
            "text": text, "file_type": file_type,
            "analysis": analysis_dict.get("analysis", ""),
        }
        session["last_response"] = analysis_dict.get("analysis", "")
        session["last_intent"]   = "document_analysis"

        await msg.delete()
        await _safe_send(update.message, format_analysis_message(analysis_dict))
        keyboard = [
            [InlineKeyboardButton("📝 Full Summary",  callback_data="doc_summary"),
             InlineKeyboardButton("🧠 Main Logic",    callback_data="doc_logic")],
            [InlineKeyboardButton("⚙️ Tech Stack",    callback_data="doc_techstack"),
             InlineKeyboardButton("🔑 Key Findings",  callback_data="doc_findings")],
            [InlineKeyboardButton("❓ Start Q&A",     callback_data="doc_qa"),
             InlineKeyboardButton("📄 Export PDF",    callback_data="doc_export_pdf")],
        ]
        await update.message.reply_text(
            "🎯 *What would you like to explore?*",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
    except Exception as e:
        logger.exception(f"File handling error: {e}")
        await msg.edit_text(f"❌ Error processing `{filename}`: {str(e)[:200]}", parse_mode=ParseMode.MARKDOWN)


# ─────────────────────────────────────────────
# TEXT HANDLER
# ─────────────────────────────────────────────
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    platform_id = str(update.effective_user.id)
    text        = update.message.text
    import app.services.message_processor as mp
    session = mp._session(platform_id)
    # Document Q&A mode
    if session.get("active_document") and session.get("doc_qa_mode"):
        await _handle_doc_qa(update, text, session)
        return
    await _process_and_reply(update, text)


async def _handle_doc_qa(update: Update, question: str, session: dict):
    doc = session["active_document"]
    await update.effective_chat.send_action("typing")
    from app.services.document_service import answer_document_question
    qa_history = session.get("doc_qa_history", [])
    answer = answer_document_question(question, doc["text"], doc["filename"], qa_history)
    qa_history.append({"role": "user", "content": question})
    qa_history.append({"role": "assistant", "content": answer})
    session["doc_qa_history"] = qa_history[-12:]
    await _safe_send(update.message, f"💬 *Q&A — {doc['filename']}*\n\n{answer}")
    keyboard = [[
        InlineKeyboardButton("❌ Exit Q&A", callback_data="doc_exit_qa"),
        InlineKeyboardButton("📄 Export Q&A PDF", callback_data="doc_export_qa"),
    ]]
    await update.message.reply_text(
        "_Still in Q&A mode. Ask another question or exit._",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


# ─────────────────────────────────────────────
# CALLBACK HANDLER
# ─────────────────────────────────────────────
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query       = update.callback_query
    await query.answer()
    data        = query.data
    platform_id = str(query.from_user.id)
    user_name   = query.from_user.first_name or "User"

    await query.message.chat.send_action("typing")

    # ── DOCUMENT CALLBACKS ───────────────────────────────
    if data.startswith("doc_"):
        import app.services.message_processor as mp
        session = mp._session(platform_id)
        doc     = session.get("active_document")
        if not doc and data not in ("doc_exit_qa",):
            await query.message.reply_text("⚠️ No document loaded. Please upload a file first.")
            return
        from app.services.document_service import answer_document_question
        questions_map = {
            "doc_summary":  "Provide a comprehensive 4-6 paragraph summary of this document.",
            "doc_logic":    "What is the main logic, core idea, and primary goal of this document? Explain in detail.",
            "doc_techstack":"List all technologies, frameworks, algorithms, tools, languages, datasets mentioned.",
            "doc_findings": "What are the 5 most important findings, results, or takeaways?",
        }
        if data in questions_map:
            answer = answer_document_question(questions_map[data], doc["text"], doc["filename"])
            label  = {"doc_summary":"Summary","doc_logic":"Main Logic",
                      "doc_techstack":"Tech Stack","doc_findings":"Key Findings"}[data]
            await _safe_send(query.message, f"*{label} — {doc['filename']}*\n\n{answer}")
        elif data == "doc_qa":
            session["doc_qa_mode"]    = True
            session["doc_qa_history"] = []
            await query.message.reply_text(
                f"❓ *Q&A Mode — {doc['filename']}*\n\nAsk anything about this document!",
                parse_mode=ParseMode.MARKDOWN,
            )
        elif data == "doc_exit_qa":
            session["doc_qa_mode"] = False
            await query.message.reply_text("✅ Q&A mode exited. Chat normally.", parse_mode=ParseMode.MARKDOWN)
        elif data == "doc_export_pdf":
            from app.utils.pdf_export import text_to_pdf
            path = text_to_pdf(doc["analysis"], title=f"Analysis - {doc['filename'][:30]}", user_name=user_name)
            with open(path, "rb") as f:
                await query.message.reply_document(document=f, filename=os.path.basename(path))
        elif data == "doc_export_qa":
            qa_history = session.get("doc_qa_history", [])
            if not qa_history:
                await query.message.reply_text("No Q&A history yet.")
                return
            qa_text = f"# Q&A — {doc['filename']}\n\n"
            for turn in qa_history:
                role = "Question" if turn["role"] == "user" else "Answer"
                qa_text += f"## {role}\n{turn['content']}\n\n"
            from app.utils.pdf_export import text_to_pdf
            path = text_to_pdf(qa_text, title=f"QA - {doc['filename'][:30]}", user_name=user_name)
            session["doc_qa_mode"] = False
            with open(path, "rb") as f:
                await query.message.reply_document(document=f, filename=os.path.basename(path))
        return

    # ── BILL SCAN CALLBACKS ──────────────────────────────
    if data.startswith("bill_"):
        if data == "bill_skip":
            await query.message.edit_text("✅ Skipped.")
            return
        if data.startswith("bill_log_"):
            total = float(data.replace("bill_log_", ""))
            db = _get_db()
            try:
                import app.services.message_processor as mp
                session = mp._session(platform_id)
                bill    = session.get("last_bill", {})
                vendor  = bill.get("vendor", "Restaurant")
                from app.services.expense_service import get_or_create_user, add_expense
                user = get_or_create_user(db, platform_id, user_name)
                r    = await add_expense(db, user.id, total, f"Bill at {vendor}", "Food")
                await query.message.edit_text(r["message"], parse_mode=ParseMode.MARKDOWN)
            finally:
                db.close()
        return

    # ── MAIN MENU CALLBACKS ──────────────────────────────
    prompts = {
        "menu_expense":   "Show expense summary and how to use expense tracker",
        "menu_price":     "Show me price tracker features",
        "menu_research":  "How to search and download research papers",
        "menu_invest":    "Give me investment guidance",
        "menu_market":    "Show market overview today",
        "menu_ai_news":   "Latest AI news today",
        "menu_sip":       "How does the SIP calculator work? Give an example.",
        "menu_currency":  "How does currency conversion work? Give an example.",
        "menu_reminders": "Show my upcoming reminders",
        "menu_split":     "How to split a bill? Give an example.",
        "menu_digest":    "How to set up personalised news digest?",
        "menu_report":    "Generate my weekly report",
        "menu_help":      "Show the full help guide",
    }
    prompt = prompts.get(data, "Help")
    db = _get_db()
    try:
        from app.services.message_processor import process_message
        result = await process_message(db, platform_id, prompt, user_name)
        await _send_result(query.message, result)
    except Exception as e:
        logger.exception(f"Callback error: {e}")
        await query.message.reply_text("❌ Something went wrong. Please try again.")
    finally:
        db.close()


# ─────────────────────────────────────────────
# CORE HELPERS
# ─────────────────────────────────────────────
async def _process_and_reply(update: Update, text: str):
    platform_id = str(update.effective_user.id)
    user_name   = update.effective_user.first_name or "User"
    await update.effective_chat.send_action("typing")
    db = _get_db()
    try:
        from app.services.message_processor import process_message
        result = await process_message(db, platform_id, text, user_name)
        await _send_result(update.message, result)
    except Exception as e:
        logger.exception(f"Handler error: {e}")
        await update.message.reply_text(
            f"❌ Error: `{str(e)[:200]}`", parse_mode=ParseMode.MARKDOWN
        )
    finally:
        db.close()


async def _send_result(message, result: dict):
    if result.get("multi"):
        await _safe_send(message, result.get("text", "📋 Weekly Report:"))
        await asyncio.sleep(0.5)
        for report in result["multi"]:
            await asyncio.sleep(0.8)
            await _safe_send(message, f"{'─'*28}\n{report['service']}")
            await asyncio.sleep(0.3)
            await _safe_send(message, report["message"])
        return

    if result.get("text"):
        await _safe_send(message, result["text"])

    file_path = result.get("file_path")
    file_type = result.get("file_type", "document")
    if file_path and os.path.exists(file_path):
        await asyncio.sleep(0.3)
        try:
            with open(file_path, "rb") as f:
                if file_type == "image":
                    await message.reply_photo(photo=f, caption="📊 Expense Chart")
                else:
                    await message.reply_document(
                        document=f,
                        filename=os.path.basename(file_path),
                        caption=f"📄 {os.path.basename(file_path).replace('_',' ').replace('.pdf','')}",
                    )
        except Exception as e:
            logger.error(f"File send error: {e}")
            await message.reply_text("❌ Could not send file.")


async def _safe_send(message, text: str):
    for chunk in _split(text, 4000):
        try:
            await message.reply_text(chunk, parse_mode=ParseMode.MARKDOWN)
        except BadRequest:
            try:
                await message.reply_text(chunk)
            except Exception as e:
                logger.error(f"Send failed: {e}")


def _split(text: str, max_len: int = 4000) -> list[str]:
    if len(text) <= max_len:
        return [text]
    chunks, buf = [], text
    while buf:
        if len(buf) <= max_len:
            chunks.append(buf)
            break
        cut = buf.rfind("\n", 0, max_len)
        if cut == -1:
            cut = max_len
        chunks.append(buf[:cut])
        buf = buf[cut:].lstrip("\n")
    return chunks
