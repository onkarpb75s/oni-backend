
import os
import uuid
import psycopg

from datetime import datetime, timezone
from psycopg.types.json import Jsonb


class MonitoringAgent:

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")

    def log_event(
        self,
        agent_name,
        action,
        status,
        job_id=None,
        details=None
    ):
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        valid_statuses = {
            "started",
            "success",
            "failed",
            "processing",
            "warning"
        }

        if status not in valid_statuses:
            raise ValueError("Invalid monitoring status")

        if job_id:
            job_id = str(uuid.UUID(str(job_id)))

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO agent_logs (
                        job_id,
                        agent_name,
                        action,
                        status,
                        details,
                        created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        job_id,
                        agent_name,
                        action,
                        status,
                        Jsonb(details or {}),
                        datetime.now(timezone.utc)
                    )
                )

                log_id = cursor.fetchone()[0]

        return {
            "agent": "Monitoring Agent",
            "log_id": str(log_id),
            "status": "recorded"
        }

    def get_job_monitoring(self, job_id):
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        job_id = str(uuid.UUID(str(job_id)))

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT id, prompt, status, error_message
                    FROM video_jobs
                    WHERE id = %s
                    """,
                    (job_id,)
                )

                job = cursor.fetchone()

                if not job:
                    raise ValueError("Video job not found")

                cursor.execute(
                    """
                    SELECT agent_name, action, status,
                           details, created_at
                    FROM agent_logs
                    WHERE job_id = %s
                    ORDER BY created_at DESC
                    LIMIT 100
                    """,
                    (job_id,)
                )

                logs = cursor.fetchall()

        return {
            "agent": "Monitoring Agent",
            "job": {
                "id": str(job[0]),
                "prompt": job[1],
                "status": job[2],
                "error_message": job[3]
            },
            "total_logs": len(logs),
            "logs": [
                {
                    "agent_name": log[0],
                    "action": log[1],
                    "status": log[2],
                    "details": log[3],
                    "created_at": log[4].isoformat()
                }
                for log in logs
            ]
        }


monitoring_agent = MonitoringAgent()


def record_agent_event(
    agent_name,
    action,
    status,
    job_id=None,
    details=None
):
    return monitoring_agent.log_event(
        agent_name,
        action,
        status,
        job_id,
        details
    )


def monitor_video_job(job_id):
    return monitoring_agent.get_job_monitoring(job_id)

