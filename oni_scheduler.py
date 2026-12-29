"""Persistent ONI scheduler. Run: python oni_scheduler.py"""
import logging
import os

import psycopg
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger
from oni.config import settings
from oni_worker import process_schedule

logger = logging.getLogger("oni.scheduler")


def claim_due_schedules(limit=5):
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    claimed = []
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH due AS (
                    SELECT id
                    FROM publishing_schedule
                    WHERE status = 'scheduled'
                      AND scheduled_at <= NOW()
                      AND platform = 'youtube'
                    ORDER BY scheduled_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT %s
                )
                UPDATE publishing_schedule AS ps
                SET status = 'publishing',
                    attempt_count = attempt_count + 1
                FROM due
                WHERE ps.id = due.id
                RETURNING ps.id, ps.video_id, ps.platform, ps.scheduled_at, ps.timezone
                """,
                (limit,),
            )
            for row in cur.fetchall():
                claimed.append({
                    "schedule_id": str(row[0]),
                    "video_id": str(row[1]),
                    "platform": row[2],
                    "scheduled_at": row[3].isoformat(),
                    "timezone": row[4],
                })
    return claimed


def run_due_batch():
    try:
        jobs = claim_due_schedules(int(os.getenv("ONI_SCHEDULER_BATCH_SIZE", "5")))
        for job in jobs:
            try:
                process_schedule(job)
            except Exception:
                logger.exception("Failed schedule %s", job["schedule_id"])
        if not jobs:
            logger.info("No due YouTube schedules.")
    except Exception:
        logger.exception("Scheduler batch failed.")


def main():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    interval = max(15, int(os.getenv("ONI_SCHEDULER_INTERVAL_SECONDS", "30")))
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        run_due_batch,
        trigger=IntervalTrigger(seconds=interval),
        id="oni_youtube_scheduler",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
        replace_existing=True,
    )
    logger.info("ONI scheduler started; polling every %s seconds.", interval)
    run_due_batch()
    scheduler.start()


if __name__ == "__main__":
    main()
