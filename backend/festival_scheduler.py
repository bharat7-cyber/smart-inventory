"""
festival_scheduler.py
Background runner handling metric aggregations and predictive alert windows.
"""
import logging
from db_session import SessionLocal
from apscheduler.schedulers.background import BackgroundScheduler

# FIXED: Clean root target
from services.festival_service import FestivalService               # ◄ FIXED IMPORTS

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_daily_festival_pipeline():
    db = SessionLocal()
    try:
        service = FestivalService(db)
        logger.info("Executing Festival Pipeline: Status Check & Sync")
        service.sync_tracking_engine()
        
        logger.info("Executing Festival Pipeline: Processing Recommendations & Reminders")
        service.run_smart_reminders()
    except Exception as e:
        logger.error(f"Error executing festival pipeline: {str(e)}")
    finally:
        db.close()

def run_realtime_aggregation():
    db = SessionLocal()
    try:
        service = FestivalService(db)
        service.aggregate_realtime_metrics()
    except Exception as e:
        logger.error(f"Error processing real-time metrics: {str(e)}")
    finally:
        db.close()

def init_festival_scheduler():
    scheduler = BackgroundScheduler()
    scheduler.add_job(run_daily_festival_pipeline, 'cron', hour=0, minute=0)
    scheduler.add_job(run_realtime_aggregation, 'interval', minutes=15)
    scheduler.start()
    logger.info("Festival Background Process Scheduler Initialized Successfully.")