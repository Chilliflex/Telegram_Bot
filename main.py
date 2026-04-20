#!/usr/bin/env python3
# main.py — AssistBot Telegram Bot Entry Point
# Run with:  python main.py

import asyncio
import sys
import os
from loguru import logger

# ── Logging ───────────────────────────────────────────────
os.makedirs("logs", exist_ok=True)
logger.remove()
logger.add(
    sys.stderr,
    level="INFO",
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
)
logger.add("logs/bot.log", rotation="10 MB", retention="7 days", level="DEBUG")

# ── Load .env ─────────────────────────────────────────────
from dotenv import load_dotenv
load_dotenv()

from app.config import settings
import app.models.database as db_module
from app.models.database import init_db
from app.handlers.telegram_handler import build_application
from app.utils.scheduler import start_scheduler


def check_config():
    errors = []
    if not settings.TELEGRAM_BOT_TOKEN:
        errors.append("TELEGRAM_BOT_TOKEN is not set in .env")
    if not settings.GROQ_API_KEY:
        errors.append("GROQ_API_KEY is not set in .env")
    if errors:
        for e in errors:
            logger.error(f"❌  {e}")
        sys.exit(1)


async def main():
    check_config()

    # 1. Init DB — this sets db_module.SessionLocal globally
    logger.info("Initialising database...")
    init_db(settings.DATABASE_URL)
    logger.info(f"Database ready: {settings.DATABASE_URL}")

    # 2. Build Telegram app
    logger.info("Building Telegram application...")
    tg_app = build_application()

    # 3. Start background scheduler
    logger.info("Starting scheduler...")
    scheduler = start_scheduler(db_module.SessionLocal, tg_app.bot)

    # 4. Banner
    logger.info("=" * 55)
    logger.info("  🤖  AssistBot is LIVE!")
    logger.info("=" * 55)
    logger.info(f"  Model   : {settings.GROQ_MODEL}")
    logger.info(f"  DB      : {settings.DATABASE_URL}")
    logger.info(f"  Alerts  : every {settings.PRICE_CHECK_INTERVAL_MINUTES} min")
    logger.info(f"  Reports : {settings.WEEKLY_REPORT_DAY} @ {settings.WEEKLY_REPORT_HOUR}:00")
    logger.info("=" * 55)
    logger.info("  Open Telegram and send /start  ✅")
    logger.info("=" * 55)

    # 5. Run polling
    try:
        await tg_app.initialize()
        await tg_app.start()
        await tg_app.updater.start_polling(
            allowed_updates=["message", "callback_query"],
            drop_pending_updates=True,
        )
        # Block forever
        await asyncio.Event().wait()
    except KeyboardInterrupt:
        logger.info("Shutdown requested...")
    finally:
        scheduler.shutdown(wait=False)
        await tg_app.updater.stop()
        await tg_app.stop()
        await tg_app.shutdown()
        logger.info("Bot stopped. Bye!")


if __name__ == "__main__":
    asyncio.run(main())
