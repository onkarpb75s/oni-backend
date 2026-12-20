
import os
import httpx


class VideoGenerationAgent:
    """
    ONI specialist responsible for submitting video-generation
    requests to providers approved by the quota manager.

    Provider-specific response adapters will be added when
    we select and verify the actual video APIs.
    """

    def __init__(self):
        self.timeout = 60

    def generate(self, prompt, provider):
        if not prompt or len(prompt.strip()) < 5:
            return {
                "success": False,
                "status": "failed",
                "error": "A valid video prompt is required."
            }

        if not provider.get("eligible", False):
            return {
                "success": False,
                "status": "rejected",
                "error": "Provider has not been approved by ONI."
            }

        provider_name = provider.get("provider", "Unknown")
        model_name = provider.get("model_name", "")

        endpoint = provider.get("generation_endpoint")
        api_key_env = provider.get("api_key_env")

        if not endpoint or not endpoint.startswith("https://"):
            return {
                "success": False,
                "status": "failed",
                "error": "A valid HTTPS generation endpoint is required."
            }

        api_key = os.getenv(api_key_env, "") if api_key_env else ""

        if not api_key:
            return {
                "success": False,
                "status": "failed",
                "error": "Provider API credentials are not configured."
            }

        payload = {
            "model": model_name,
            "prompt": prompt.strip()
        }

        try:
            response = httpx.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json"
                },
                json=payload,
                timeout=self.timeout
            )

            response.raise_for_status()
            data = response.json()

            job_id = (
                data.get("job_id")
                or data.get("id")
                or data.get("task_id")
            )

            video_url = (
                data.get("video_url")
                or data.get("url")
            )

            if not job_id and not video_url:
                return {
                    "success": False,
                    "status": "submitted_unconfirmed",
                    "provider": provider_name,
                    "model_name": model_name,
                    "error": (
                        "Provider responded, but its response "
                        "did not contain a recognized job ID "
                        "or video URL. A provider adapter is needed."
                    )
                }

            return {
                "success": True,
                "status": (
                    "completed" if video_url else "processing"
                ),
                "provider": provider_name,
                "model_name": model_name,
                "job_id": job_id,
                "video_url": video_url,
                "message": (
                    "Video returned successfully."
                    if video_url
                    else "Generation request submitted successfully."
                )
            }

        except httpx.HTTPStatusError as exc:
            return {
                "success": False,
                "status": "failed",
                "provider": provider_name,
                "error": (
                    f"Provider returned HTTP "
                    f"{exc.response.status_code}."
                )
            }

        except httpx.RequestError:
            return {
                "success": False,
                "status": "failed",
                "provider": provider_name,
                "error": "Could not connect to the video provider."
            }

        except ValueError:
            return {
                "success": False,
                "status": "failed",
                "provider": provider_name,
                "error": "Provider returned an invalid JSON response."
            }


video_generation_agent = VideoGenerationAgent()


def generate_video(prompt, provider):
    return video_generation_agent.generate(prompt, provider)

