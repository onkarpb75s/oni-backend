"""YouTube Data API upload adapter using an OAuth refresh token.

Required environment variables:
  YOUTUBE_CLIENT_ID
  YOUTUBE_CLIENT_SECRET
  YOUTUBE_REFRESH_TOKEN
  YOUTUBE_TOKEN_URI (optional; defaults to Google's token endpoint)

The refresh token must be generated for the same Google OAuth client and
YouTube channel that the user authorized. Do not commit credentials.
"""
import os
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube.upload"


def _credentials():
    client_id = os.getenv("YOUTUBE_CLIENT_ID", "")
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET", "")
    refresh_token = os.getenv("YOUTUBE_REFRESH_TOKEN", "")
    if not all((client_id, client_secret, refresh_token)):
        raise RuntimeError(
            "YouTube OAuth is not configured. Set YOUTUBE_CLIENT_ID, "
            "YOUTUBE_CLIENT_SECRET and YOUTUBE_REFRESH_TOKEN."
        )
    return Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=os.getenv(
            "YOUTUBE_TOKEN_URI", "https://oauth2.googleapis.com/token"
        ),
        client_id=client_id,
        client_secret=client_secret,
        scopes=[YOUTUBE_SCOPE],
    )


def upload_video(
    file_path: str,
    title: str,
    description: str = "",
    privacy_status: str = "private",
    category_id: str = "28",
):
    path = Path(file_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError("A non-empty video file is required.")
    if privacy_status not in {"private", "unlisted", "public"}:
        raise ValueError("privacy_status must be private, unlisted or public")

    youtube = build(
        "youtube", "v3", credentials=_credentials(),
        cache_discovery=False
    )
    body = {
        "snippet": {
            "title": (title or "ONI AI Video")[:100],
            "description": description[:5000],
            "categoryId": str(category_id),
        },
        "status": {"privacyStatus": privacy_status},
    }
    media = MediaFileUpload(
        str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024,
        resumable=True,
    )
    request = youtube.videos().insert(
        part="snippet,status", body=body, media_body=media
    )
    response = None
    while response is None:
        _, response = request.next_chunk()
    return {
        "video_id": response["id"],
        "url": f"https://www.youtube.com/watch?v={response['id']}",
        "privacy_status": privacy_status,
    }
