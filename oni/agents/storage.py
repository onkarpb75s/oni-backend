
import os
import mimetypes
import uuid

from pathlib import Path
import psycopg

from vercel.blob import sync as blob


class StorageAgent:
    """
    ONI Storage Agent.

    Uploads generated video files to Vercel Blob
    and records their metadata in Neon PostgreSQL.
    """

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")
        self.blob_access = os.getenv("BLOB_ACCESS", "public")

        if self.blob_access not in ("public", "private"):
            raise ValueError(
                "BLOB_ACCESS must be public or private."
            )

    def store_video(
        self,
        file_path,
        job_id,
        duration_seconds=None,
        resolution=None
    ):
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        if not os.getenv("BLOB_STORE_ID") and not os.getenv(
            "BLOB_READ_WRITE_TOKEN"
        ) and not os.getenv("VERCEL_BLOB_READ_WRITE_TOKEN"):
            raise RuntimeError(
                "Vercel Blob credentials are not configured."
            )

        try:
            job_uuid = uuid.UUID(str(job_id))
        except ValueError:
            raise ValueError("Invalid video job ID.")

        path = Path(file_path)

        if not path.is_file():
            raise FileNotFoundError("Video file does not exist.")

        file_size = path.stat().st_size

        if file_size == 0:
            raise ValueError("Video file is empty.")

        content_type, _ = mimetypes.guess_type(path.name)

        if not content_type or not content_type.startswith("video/"):
            raise ValueError("Unsupported video file type.")

        pathname = (
            f"videos/{job_uuid}/{path.name}"
        )

        # Upload the file using the official Vercel Blob
        # Python SDK. Streaming avoids loading the entire
        # video into memory.
        with path.open("rb") as video_file:
            uploaded = blob.put_blob(
                pathname,
                video_file,
                access=self.blob_access,
                content_length=file_size,
                content_type=content_type,
                add_random_suffix=True
            )

        # Save the uploaded video's metadata in Neon.
        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO generated_videos (
                        job_id,
                        blob_url,
                        blob_path,
                        duration_seconds,
                        resolution,
                        status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id, created_at
                    """,
                    (
                        job_uuid,
                        uploaded.url,
                        uploaded.pathname,
                        duration_seconds,
                        resolution,
                        "stored"
                    )
                )

                row = cursor.fetchone()

        return {
            "success": True,
            "agent": "Storage Agent",
            "video_id": str(row[0]),
            "job_id": str(job_uuid),
            "blob_url": uploaded.url,
            "blob_path": uploaded.pathname,
            "file_size_bytes": file_size,
            "content_type": content_type,
            "access": self.blob_access,
            "status": "stored"
        }

    def run(
        self,
        file_path,
        job_id,
        duration_seconds=None,
        resolution=None
    ):
        return self.store_video(
            file_path=file_path,
            job_id=job_id,
            duration_seconds=duration_seconds,
            resolution=resolution
        )


storage_agent = StorageAgent()


def store_generated_video(
    file_path,
    job_id,
    duration_seconds=None,
    resolution=None
):
    return storage_agent.run(
        file_path,
        job_id,
        duration_seconds,
        resolution
    )

