
import os
import uuid
import psycopg

from datetime import datetime, timezone
from zoneinfo import ZoneInfo


class SchedulingAgent:
    """
    ONI Scheduling Agent.

    Creates and manages publishing schedules in Neon.
    """

    SUPPORTED_PLATFORMS = {
        "youtube",
        "instagram",
        "linkedin"
    }

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")

    def schedule_video(
        self,
        video_id,
        platform,
        scheduled_at,
        timezone_name="Europe/Berlin"
    ):
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        platform = platform.lower().strip()

        if platform not in self.SUPPORTED_PLATFORMS:
            raise ValueError("Unsupported publishing platform.")

        try:
            video_uuid = uuid.UUID(str(video_id))
        except ValueError:
            raise ValueError("Invalid video ID.")

        try:
            zone = ZoneInfo(timezone_name)
        except Exception:
            raise ValueError("Invalid timezone.")

        if isinstance(scheduled_at, str):
            scheduled_at = datetime.fromisoformat(
                scheduled_at.replace("Z", "+00:00")
            )

        if not isinstance(scheduled_at, datetime):
            raise ValueError("Invalid scheduled date and time.")

        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=zone)

        scheduled_at = scheduled_at.astimezone(timezone.utc)

        if scheduled_at <= datetime.now(timezone.utc):
            raise ValueError("Cannot schedule a video in the past.")

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT id
                    FROM generated_videos
                    WHERE id = %s
                      AND status = 'stored'
                    """,
                    (video_uuid,)
                )

                video = cursor.fetchone()

                if not video:
                    raise ValueError(
                        "Video does not exist or is not stored."
                    )

                cursor.execute(
                    """
                    INSERT INTO publishing_schedule (
                        video_id,
                        platform,
                        scheduled_at,
                        timezone,
                        status
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id, video_id, platform,
                              scheduled_at, timezone, status
                    """,
                    (
                        video_uuid,
                        platform,
                        scheduled_at,
                        timezone_name,
                        "scheduled"
                    )
                )

                row = cursor.fetchone()

        return {
            "success": True,
            "agent": "Scheduling Agent",
            "schedule_id": str(row[0]),
            "video_id": str(row[1]),
            "platform": row[2],
            "scheduled_at": row[3].isoformat(),
            "timezone": row[4],
            "status": row[5]
        }

    def get_due_schedules(self, limit=20):
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, video_id, platform,
                           scheduled_at, timezone, status
                    FROM publishing_schedule
                    WHERE status = 'scheduled'
                      AND scheduled_at <= NOW()
                    ORDER BY scheduled_at ASC
                    LIMIT %s
                    """,
                    (limit,)
                )

                rows = cursor.fetchall()

        return [
            {
                "schedule_id": str(row[0]),
                "video_id": str(row[1]),
                "platform": row[2],
                "scheduled_at": row[3].isoformat(),
                "timezone": row[4],
                "status": row[5]
            }
            for row in rows
        ]


scheduling_agent = SchedulingAgent()


def schedule_video(
    video_id,
    platform,
    scheduled_at,
    timezone_name="Europe/Berlin"
):
    return scheduling_agent.schedule_video(
        video_id,
        platform,
        scheduled_at,
        timezone_name
    )


def get_due_schedules(limit=20):
    return scheduling_agent.get_due_schedules(limit)

