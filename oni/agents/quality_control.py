
import httpx
from urllib.parse import urlparse


class QualityControlAgent:
    """
    ONI agent responsible for checking generated video files
    before they move to storage and publishing.
    """

    def __init__(self):
        self.timeout = 20
        self.max_file_size = 500 * 1024 * 1024  # 500 MB
        self.allowed_formats = {
            "video/mp4",
            "video/webm",
            "video/quicktime"
        }

    def validate_video(self, video):
        video_url = video.get("video_url")

        result = {
            "agent": "Quality Control Agent",
            "approved": False,
            "checks": {},
            "errors": []
        }

        if not video_url:
            result["errors"].append("Video URL is missing.")
            return result

        parsed_url = urlparse(video_url)

        if parsed_url.scheme != "https" or not parsed_url.netloc:
            result["errors"].append(
                "Video URL must be a valid HTTPS URL."
            )
            return result

        result["checks"]["valid_url"] = True

        try:
            response = httpx.head(
                video_url,
                follow_redirects=True,
                timeout=self.timeout
            )

            # Some providers do not support HEAD requests.
            if response.status_code in (405, 501):
                response = httpx.get(
                    video_url,
                    headers={"Range": "bytes=0-0"},
                    follow_redirects=True,
                    timeout=self.timeout
                )

            response.raise_for_status()

            content_type = response.headers.get(
                "content-type", ""
            ).split(";")[0].lower()

            content_length = response.headers.get(
                "content-length"
            )

            result["checks"]["accessible"] = True
            result["checks"]["content_type"] = content_type

            if content_type not in self.allowed_formats:
                result["errors"].append(
                    "Unsupported or unverified video format."
                )
            else:
                result["checks"]["format_valid"] = True

            if content_length:
                file_size = int(content_length)

                result["checks"]["file_size_bytes"] = file_size

                if file_size > self.max_file_size:
                    result["errors"].append(
                        "Video exceeds ONI's 500 MB size limit."
                    )
                else:
                    result["checks"]["file_size_valid"] = True
            else:
                result["checks"]["file_size_valid"] = None

            result["approved"] = (
                result["checks"].get("format_valid", False)
                and result["checks"].get(
                    "file_size_valid"
                ) is not False
                and not result["errors"]
            )

        except (httpx.HTTPError, ValueError):
            result["errors"].append(
                "Video could not be accessed or inspected."
            )

        return result


quality_control_agent = QualityControlAgent()


def validate_generated_video(video):
    return quality_control_agent.validate_video(video)

