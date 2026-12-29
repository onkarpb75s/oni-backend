"""ONI publishing worker. Imports the existing oni.config package from the repo."""
import logging
import os
import tempfile
from pathlib import Path

import httpx
import psycopg
from oni.config import settings
from oni_youtube_publisher import upload_video

logger = logging.getLogger("oni.worker")


def _load_job(schedule_id):
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ps.id, ps.video_id, ps.platform, ps.status, gv.blob_url
                FROM publishing_schedule ps
                JOIN generated_videos gv ON gv.id = ps.video_id
                WHERE ps.id = %s
                """,
                (schedule_id,),
            )
            row = cur.fetchone()
    if not row:
        raise ValueError("Publishing schedule or stored video not found.")
    return {
        "schedule_id": str(row[0]),
        "video_id": str(row[1]),
        "platform": row[2],
        "status": row[3],
        "video_url": row[4],
    }


def _update_schedule(schedule_id, status, youtube_video_id=None, error_message=None):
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
                (status, status, (error_message or "")[:1000], youtube_video_id, schedule_id),
            )


def _download_video(url, target):
    if not url or not url.startswith("https://"):
        raise ValueError("Stored video URL must be an HTTPS URL.")
    max_bytes = int(os.getenv("ONI_MAX_VIDEO_BYTES", str(500 * 1024 * 1024)))
    total = 0
    with httpx.stream("GET", url, timeout=httpx.Timeout(180, connect=20), follow_redirects=True) as response:
        response.raise_for_status()
        content_type = response.headers.get("content-type", "").split(";")[0].lower()
        if content_type not in {"video/mp4", "application/octet-stream"}:
            raise ValueError(f"Expected MP4, received {content_type or 'unknown content type'}.")
        with open(target, "wb") as file_obj:
            for chunk in response.iter_bytes(1024 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Video exceeds ONI_MAX_VIDEO_BYTES.")
                file_obj.write(chunk)
    if total == 0:
        raise ValueError("Downloaded video is empty.")
    return total


def process_schedule(schedule):
    schedule_id = schedule["schedule_id"]
    job = _load_job(schedule_id)
    if job["status"] != "publishing":
        logger.info("Skipping %s: status is %s", schedule_id, job["status"])
        return
    if job["platform"] != "youtube":
        _update_schedule(schedule_id, "failed", error_message="Only YouTube is enabled in this migration.")
        return

    try:
        with tempfile.TemporaryDirectory(prefix="oni-youtube-") as temp_dir:
            video_path = Path(temp_dir) / "oni-video.mp4"
            _download_video(job["video_url"], video_path)
            result = upload_video(
                str(video_path),
                title=os.getenv("ONI_YOUTUBE_DEFAULT_TITLE", "ONI AI Video"),
                description=os.getenv("ONI_YOUTUBE_DEFAULT_DESCRIPTION", "Created with ONI AI Video Factory."),
                privacy_status=os.getenv("ONI_YOUTUBE_PRIVACY_STATUS", "private"),
                category_id=os.getenv("ONI_YOUTUBE_CATEGORY_ID", "28"),
            )
        _update_schedule(schedule_id, "published", youtube_video_id=result["video_id"])
        logger.info("Published %s as %s", schedule_id, result["video_id"])
    except Exception as exc:
        _update_schedule(schedule_id, "failed", error_message=str(exc))
        logger.exception("Publishing failed for %s", schedule_id)
        raise
