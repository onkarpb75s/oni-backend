
import os
import uuid
import psycopg


class PublishingAgent:
    """
    ONI Publishing Agent.

    Retrieves stored videos and prepares publishing requests
    for supported social platforms.

    Platform-specific OAuth and upload adapters will be
    connected separately.
    """

    SUPPORTED_PLATFORMS = {
        "youtube",
        "instagram",
        "linkedin"
    }

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")

    def get_publishing_job(self, schedule_id):
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        try:
            schedule_uuid = uuid.UUID(str(schedule_id))
        except ValueError:
            raise ValueError("Invalid schedule ID.")

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        ps.id,
                        ps.video_id,
                        ps.platform,
                        ps.scheduled_at,
                        ps.status,
                        gv.blob_url,
                        gv.blob_path
                    FROM publishing_schedule ps
                    JOIN generated_videos gv
                        ON ps.video_id = gv.id
                    WHERE ps.id = %s
                    """,
                    (schedule_uuid,)
                )

                row = cursor.fetchone()

        if not row:
            raise ValueError("Publishing schedule not found.")

        return {
            "schedule_id": str(row[0]),
            "video_id": str(row[1]),
            "platform": row[2],
            "scheduled_at": row[3].isoformat(),
            "status": row[4],
            "video_url": row[5],
            "blob_path": row[6]
        }

    def prepare_publishing(self, schedule_id):
        job = self.get_publishing_job(schedule_id)

        platform = job["platform"].lower()

        if platform not in self.SUPPORTED_PLATFORMS:
            raise ValueError("Unsupported publishing platform.")

        if job["status"] != "scheduled":
            raise ValueError(
                "This schedule is not in scheduled status."
            )

        if not job["video_url"]:
            raise ValueError("Stored video URL is missing.")

        return {
            "success": True,
            "agent": "Publishing Agent",
            "status": "ready_for_publishing",
            "platform": platform,
            "schedule_id": job["schedule_id"],
            "video_id": job["video_id"],
            "video_url": job["video_url"],
            "message": (
                "Video is ready for the platform-specific "
                "publishing adapter."
            )
        }


publishing_agent = PublishingAgent()


def prepare_video_for_publishing(schedule_id):
    return publishing_agent.prepare_publishing(schedule_id)

