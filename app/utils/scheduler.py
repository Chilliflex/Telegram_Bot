# app/utils/scheduler.py
import asyncio
from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from loguru import logger
from app.config import settings


async def check_price_alerts(SessionLocal, bot):
    from app.models.database import PriceAlert, User
    from app.services.price_service import get_amazon_product_price, search_amazon_product, should_trigger_alert
    db = SessionLocal()
    try:
        alerts = db.query(PriceAlert).filter(PriceAlert.is_active == True).all()
        logger.info(f"Checking {len(alerts)} price alerts...")
        for alert in alerts:
            try:
                current_price = None
                if alert.product_url:
                    data = await get_amazon_product_price(alert.product_url)
                    current_price = data.get("price")
                else:
                    results = await search_amazon_product(alert.product_name)
                    priced = [r for r in results if r.get("price")]
                    if priced:
                        best = min(priced, key=lambda x: x["price"])
                        current_price = best["price"]
                        alert.product_url = best.get("url")
                if current_price:
                    history = alert.price_history or []
                    history.append({"ts": datetime.utcnow().isoformat(), "price": current_price})
                    alert.price_history = history[-168:]
                    alert.current_price = current_price
                    alert.last_checked  = datetime.utcnow()
                    should_fire, reason = should_trigger_alert(
                        {"target_price": alert.target_price,
                         "use_weekly_low": alert.use_weekly_low,
                         "price_history": history},
                        current_price
                    )
                    if should_fire:
                        user = db.query(User).filter(User.id == alert.user_id).first()
                        if user and user.platform_id:
                            await bot.send_message(
                                chat_id=user.platform_id,
                                text=(f"🔔 *Price Alert: {alert.product_name[:50]}*\n\n"
                                      f"{reason}\n\n🔗 {alert.product_url or 'Check Amazon.in'}"),
                                parse_mode="Markdown"
                            )
                db.commit()
            except Exception as e:
                logger.error(f"Alert check error {alert.product_name}: {e}")
                db.rollback()
    finally:
        db.close()


async def check_reminders(SessionLocal, bot):
    """
    Runs every 60 seconds.
    Compares reminder.remind_at (stored as UTC) against utcnow().
    """
    from app.services.extras_service import get_due_reminders
    from app.models.database import User
    db = SessionLocal()
    try:
        due = get_due_reminders(db)
        for reminder in due:
            try:
                user = db.query(User).filter(User.id == reminder.user_id).first()
                if user and user.platform_id:
                    await bot.send_message(
                        chat_id=user.platform_id,
                        text=f"⏰ *Reminder!*\n\n🔔 {reminder.message}",
                        parse_mode="Markdown"
                    )
                    reminder.is_sent = True
                    db.commit()
                    logger.info(f"Reminder fired for {user.platform_id}: {reminder.message[:50]}")
            except Exception as e:
                logger.error(f"Reminder send error: {e}")
                try:
                    reminder.is_sent = True
                    db.commit()
                except Exception:
                    db.rollback()
    except Exception as e:
        logger.error(f"check_reminders error: {e}")
    finally:
        db.close()


async def check_news_digests(SessionLocal, bot):
    """
    Runs every minute.
    Fires digest for users whose digest_hour matches current IST hour,
    but only once per hour (tracked by last_digest_sent column).
    """
    from app.models.database import User
    from app.services.extras_service import get_personalised_digest, now_ist
    db = SessionLocal()
    try:
        now_i        = now_ist()
        current_hour = now_i.hour
        current_min  = now_i.minute

        # Only fire in the first 2 minutes of the hour to avoid duplicate sends
        if current_min > 2:
            return

        users = db.query(User).filter(
            User.digest_enabled == True,
            User.digest_hour == current_hour,
            User.news_topics != "",
            User.news_topics != None,
        ).all()

        for user in users:
            try:
                # Check last_digest_sent to avoid duplicate in same hour
                last_sent = getattr(user, 'last_digest_sent', None)
                if last_sent:
                    diff_hours = (now_i - last_sent).total_seconds() / 3600
                    if diff_hours < 23:   # already sent within last 23 hours
                        continue

                topics = [t.strip() for t in user.news_topics.split(",") if t.strip()]
                if not topics:
                    continue

                digest = await get_personalised_digest(topics)
                await bot.send_message(
                    chat_id=user.platform_id,
                    text=digest,
                    parse_mode="Markdown"
                )
                # Update last sent time (store as IST naive)
                if hasattr(user, 'last_digest_sent'):
                    user.last_digest_sent = now_i
                    db.commit()
                logger.info(f"Digest sent to {user.platform_id} at {now_i.strftime('%H:%M')} IST")
            except Exception as e:
                logger.error(f"Digest send error for {user.platform_id}: {e}")
    except Exception as e:
        logger.error(f"check_news_digests error: {e}")
    finally:
        db.close()


async def send_weekly_reports(SessionLocal, bot):
    from app.models.database import User
    from app.services.report_service import generate_weekly_report
    db = SessionLocal()
    try:
        users = db.query(User).all()
        for user in users:
            try:
                reports = generate_weekly_report(db, user.id, user_name=user.name or "User")
                await bot.send_message(
                    chat_id=user.platform_id,
                    text=f"📋 *Weekly Report — {datetime.now().strftime('%d %b %Y')}* 👇",
                    parse_mode="Markdown"
                )
                await asyncio.sleep(0.5)
                for report in reports:
                    await bot.send_message(
                        chat_id=user.platform_id,
                        text=report["message"], parse_mode="Markdown"
                    )
                    await asyncio.sleep(1)
            except Exception as e:
                logger.error(f"Weekly report error {user.platform_id}: {e}")
    finally:
        db.close()


def start_scheduler(SessionLocal, bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()

    scheduler.add_job(
        check_price_alerts,
        trigger=IntervalTrigger(minutes=settings.PRICE_CHECK_INTERVAL_MINUTES),
        args=[SessionLocal, bot], id="price_alerts", name="Price Alerts",
    )
    # Reminders: every 60 seconds — critical for on-time delivery
    scheduler.add_job(
        check_reminders,
        trigger=IntervalTrigger(seconds=60),
        args=[SessionLocal, bot], id="reminders", name="Reminders",
    )
    # News digest: every minute (guards internally against duplicate sends)
    scheduler.add_job(
        check_news_digests,
        trigger=IntervalTrigger(minutes=1),
        args=[SessionLocal, bot], id="news_digest", name="News Digest",
    )
    # Weekly report
    day_map = {"monday":"mon","tuesday":"tue","wednesday":"wed","thursday":"thu",
               "friday":"fri","saturday":"sat","sunday":"sun"}
    day = day_map.get(settings.WEEKLY_REPORT_DAY.lower(), "mon")
    scheduler.add_job(
        send_weekly_reports,
        trigger=CronTrigger(day_of_week=day, hour=settings.WEEKLY_REPORT_HOUR, minute=0),
        args=[SessionLocal, bot], id="weekly_reports", name="Weekly Reports",
    )

    scheduler.start()
    logger.info(
        f"Scheduler started:\n"
        f"  Price alerts : every {settings.PRICE_CHECK_INTERVAL_MINUTES} min\n"
        f"  Reminders    : every 60 sec (UTC comparison)\n"
        f"  News digest  : every 1 min (fires at digest_hour IST)\n"
        f"  Weekly report: {day} @ {settings.WEEKLY_REPORT_HOUR}:00"
    )
    return scheduler
