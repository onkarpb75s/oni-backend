
import os
import uuid
import tempfile
import mimetypes
from pathlib import Path
from urllib.parse import urlparse

import httpx
import psycopg

from vercel.blob import sync as blob


MAX_VIDEO_SIZE = 500 * 1024 * 1024
MAGIC_HOUR_HOST = "videos.magichour.ai"


class StorageAgent:
    """
    ONI Storage Agent.

    Downloads generated videos and stores them in
    Vercel Blob, then records metadata in Neon.
    """

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")
        self.blob_access = os.getenv("BLOB_ACCESS", "public")

        if self.blob_access not in ("public", "private"):
            raise ValueError(
                "BLOB_ACCESS must be public or private."
            )

    def _check_configuration(self):
        if not self.database_url:
            raise RuntimeError(
                "DATABASE_URL is not configured."
            )

        if not (
            os.getenv("BLOB_READ_WRITE_TOKEN")
            or os.getenv("VERCEL_BLOB_READ_WRITE_TOKEN")
            or os.getenv("BLOB_STORE_ID")
        ):
            raise RuntimeError(
                "Vercel Blob credentials are not configured."
            )

    def _download_magic_hour_video(self, video_url, destination):
        parsed = urlparse(video_url)

        if (
            parsed.scheme != "https"
            or parsed.hostname != MAGIC_HOUR_HOST
            or parsed.username
            or parsed.password
        ):
            raise ValueError(
                "Invalid Magic Hour video download URL."
            )

        total_bytes = 0

        with httpx.stream(
            "GET",
            video_url,
            timeout=httpx.Timeout(120.0, connect=15.0),
            follow_redirects=False
        ) as response:

            response.raise_for_status()

            content_type = response.headers.get(
                "content-type", ""
            ).split(";")[0].lower()

            if content_type not in (
                "video/mp4",
                "application/octet-stream"
            ):
                raise ValueError(
                    "The download is not a supported MP4 video."
                )

            declared_size = response.headers.get(
                "content-length"
            )

            if declared_size:
                if int(declared_size) > MAX_VIDEO_SIZE:
                    raise ValueError(
                        "Video exceeds the 500 MB size limit."
                    )

            with open(destination, "wb") as output:
                for chunk in response.iter_bytes(
                    chunk_size=1024 * 1024
                ):
                    if not chunk:
                        continue

                    total_bytes += len(chunk)

                    if total_bytes > MAX_VIDEO_SIZE:
                        raise ValueError(
                            "Video exceeds the 500 MB size limit."
                        )

                    output.write(chunk)

        if total_bytes == 0:
            raise ValueError("Downloaded video is empty.")

        return total_bytes

    def _upload_file(
        self,
        file_path,
        job_id=None,
        duration_seconds=None,
        resolution=None
    ):
        self._check_configuration()

        path = Path(file_path)

        if not path.is_file():
            raise FileNotFoundError(
                "Video file does not exist."
            )

        file_size = path.stat().st_size

        if file_size <= 0 or file_size > MAX_VIDEO_SIZE:
            raise ValueError(
                "Video file is empty or exceeds 500 MB."
            )

        content_type, _ = mimetypes.guess_type(path.name)

        if content_type != "video/mp4":
            raise ValueError(
                "Only MP4 video files are supported."
            )

        job_uuid = None

        if job_id is not None:
            try:
                job_uuid = uuid.UUID(str(job_id))
            except ValueError:
                raise ValueError("Invalid video job ID.")

        pathname_id = job_uuid or uuid.uuid4()

        pathname = (
            f"videos/{pathname_id}/{uuid.uuid4()}.mp4"
        )

        with path.open("rb") as video_file:
            uploaded = blob.put_blob(
                pathname,
                video_file,
                access=self.blob_access,
                content_length=file_size,
                content_type=content_type,
                add_random_suffix=True
            )

        try:
            with psycopg.connect(
                self.database_url
            ) as connection:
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

        except Exception:
            # Remove the uploaded object if the database
            # record could not be created.
            try:
                blob.delete_blob(uploaded.url)
            except Exception:
                pass

            raise

        return {
            "success": True,
            "agent": "Storage Agent",
            "video_id": str(row[0]),
            "job_id": (
                str(job_uuid) if job_uuid else None
            ),
            "blob_url": uploaded.url,
            "blob_path": uploaded.pathname,
            "file_size_bytes": file_size,
            "content_type": content_type,
            "access": self.blob_access,
            "status": "stored"
        }

    def store_video(
        self,
        file_path,
        job_id=None,
        duration_seconds=None,
        resolution=None
    ):
        return self._upload_file(
            file_path,
            job_id,
            duration_seconds,
            resolution
        )

    def store_video_from_url(
        self,
        video_url,
        job_id=None,
        duration_seconds=5,
        resolution="854x480"
    ):
        self._check_configuration()

        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "generated_video.mp4"

            file_size = self._download_magic_hour_video(
                video_url,
                video_path
            )

            result = self._upload_file(
                video_path,
                job_id,
                duration_seconds,
                resolution
            )

            result["source"] = "Magic Hour"
            result["file_size_bytes"] = file_size

            return result

    def run(
        self,
        file_path,
        job_id=None,
        duration_seconds=None,
        resolution=None
    ):
        return self.store_video(
            file_path,
            job_id,
            duration_seconds,
            resolution
        )


storage_agent = StorageAgent()


def store_generated_video(
    file_path,
    job_id=None,
    duration_seconds=None,
    resolution=None
):
    return storage_agent.store_video(
        file_path,
        job_id,
        duration_seconds,
        resolution
    )


def store_magic_hour_video(
    video_url,
    job_id=None,
    duration_seconds=5,
    resolution="854x480"
):
    return storage_agent.store_video_from_url(
        video_url,
        job_id,
        duration_seconds,
        resolution
    )
