"""Publishing worker for due schedules."""
import logging
import os
import tempfile
from pathlib import Path

import httpx
import psycopg

from oni.config import settings
from oni.publishers.youtube_publisher import upload_video

logger = logging.getLogger("oni.worker")


def _load_job(schedule_id: str):
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ps.id, ps.video_id, ps.platform, ps.status,
                       gv.blob_url, gv.title
                FROM publishing_schedule ps
                JOIN generated_videos gv ON gv.id = ps.video_id
                WHERE ps.id = %s
                """,
                (schedule_id,),
            )
            row = cur.fetchone()
    if not row:
        raise ValueError("Publishing schedule or stored video not found")
    return {
        "schedule_id": str(row[0]),
        "video_id": str(row[1]),
        "platform": row[2],
        "status": row[3],
        "video_url": row[4],
        "title": row[5] or "ONI AI Video",
    }


def _set_schedule_result(schedule_id, status, youtube_video_id=None, error=None):
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE publishing_schedule
                SET status = %s,
                    published_at = CASE WHEN %s = 'published' THEN NOW() ELSE published_at END,
                    error_message = %s,
                    youtube_video_id = COALESCE(%s, youtube_video_id)
                WHERE id = %s
                """,
                (status, status, (error or "")[:1000], youtube_video_id, schedule_id),
            )


def _download_video(url: str, destination: Path):
    if not url or not url.startswith("https://"):
        raise ValueError("Stored video URL must be HTTPS")
    total = 0
    max_bytes = int(os.getenv("ONI_MAX_VIDEO_BYTES", str(500 * 1024 * 1024)))
    with httpx.stream("GET", url, timeout=httpx.Timeout(180, connect=20), follow_redirects=True) as response:
        response.raise_for_status()
        content_type = response.headers.get("content-type", "").split(";")[0].lower()
        if content_type not in ("video/mp4", "application/octet-stream"):
            raise ValueError(f"Expected MP4, received {content_type or 'unknown content type'}")
        with destination.open("wb") as out:
            for chunk in response.iter_bytes(1024 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Video exceeds ONI_MAX_VIDEO_BYTES")
                out.write(chunk)
    if total == 0:
        raise ValueError("Downloaded video is empty")
    return total


def process_schedule(schedule: dict):
    """Process one already-claimed schedule.

    This worker is intentionally YouTube-only. It records success/failure in
    Neon. Configure OAuth env vars before enabling the scheduler.
    """
    schedule_id = schedule["schedule_id"]
    job = _load_job(schedule_id)
    if job["status"] != "publishing":
        logger.info("Skipping schedule %s in status %s", schedule_id, job["status"])
        return

    if job["platform"] != "youtube":
        _set_schedule_result(schedule_id, "failed", error="Only YouTube publishing is enabled in this release.")
        return

    try:
        with tempfile.TemporaryDirectory(prefix="oni-publish-") as temp_dir:
            video_path = Path(temp_dir) / "oni-video.mp4"
            _download_video(job["video_url"], video_path)
            result = upload_video(
                file_path=str(video_path),
                title=job["title"],
                description=os.getenv("ONI_YOUTUBE_DEFAULT_DESCRIPTION", "Created with ONI AI Video Factory."),
                privacy_status=os.getenv("ONI_YOUTUBE_PRIVACY_STATUS", "private"),
                category_id=os.getenv("ONI_YOUTUBE_CATEGORY_ID", "28"),
            )
        _set_schedule_result(
            schedule_id,
            "published",
            youtube_video_id=result["video_id"],
            error=None,
        )
        logger.info("Published schedule %s as YouTube video %s", schedule_id, result["video_id"])
    except Exception as exc:
        _set_schedule_result(schedule_id, "failed", error=str(exc))
        logger.exception("YouTube publish failed for schedule %s", schedule_id)
        raise
