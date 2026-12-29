
import os
import json
import httpx


class ScriptAgent:
    """
    ONI Script Agent:
    Converts a user's video idea into a structured
    production-ready script for AI video generation.
    """

    def __init__(self):
        self.api_key = os.getenv("GROQ_API_KEY", "")
        self.model = os.getenv(
            "GROQ_MODEL",
            "llama-3.3-70b-versatile"
        )
        self.api_url = os.getenv(
            "GROQ_CHAT_COMPLETIONS_URL",
            "https://api.groq.com/openai/v1/chat/completions"
        )

    def generate_script(
        self,
        prompt,
        duration_seconds=30,
        style="cinematic",
        target_platform="youtube"
    ):
        if not self.api_key:
            raise RuntimeError(
                "GROQ_API_KEY is not configured"
            )

        prompt = prompt.strip()

        if len(prompt) < 5:
            raise ValueError(
                "Please provide a more detailed video idea."
            )

        if duration_seconds < 5 or duration_seconds > 180:
            raise ValueError(
                "Video duration must be between 5 and 180 seconds."
            )

        system_prompt = """
You are ONI's professional AI Video Script Agent.

Transform the user's idea into a production-ready
short-form video script.

Return ONLY valid JSON using this structure:

{
  "title": "Video title",
  "description": "Short video description",
  "duration_seconds": 30,
  "style": "cinematic",
  "target_platform": "youtube",
  "hook": "Opening attention-grabbing line",
  "scenes": [
    {
      "scene_number": 1,
      "duration_seconds": 5,
      "visual_description": "What viewers see",
      "video_generation_prompt": "Detailed visual prompt for an AI video model",
      "voiceover": "Narration for this scene",
      "on_screen_text": "Text displayed on screen",
      "camera_direction": "Camera movement and framing"
    }
  ],
  "full_voiceover": "Complete narration",
  "call_to_action": "Closing call to action",
  "social_caption": "Suggested social media caption",
  "hashtags": ["#AI", "#Technology"]
}

Rules:
- Match the requested duration as closely as possible.
- Scene durations must add up to the requested duration.
- Make every scene visually descriptive.
- Keep video-generation prompts independent and usable.
- Avoid copyrighted characters, existing film footage,
  and requests to imitate living artists.
- Do not invent statistics or factual claims.
- Return valid JSON only.
"""

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": (
                        f"Video idea: {prompt}\n"
                        f"Duration: {duration_seconds} seconds\n"
                        f"Visual style: {style}\n"
                        f"Target platform: {target_platform}"
                    )
                }
            ],
            "temperature": 0.7,
            "response_format": {
                "type": "json_object"
            },
            "stream": False
        }

        try:
            response = httpx.post(
                self.api_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                },
                json=payload,
                timeout=60
            )

            response.raise_for_status()

            content = response.json()[
                "choices"
            ][0]["message"]["content"]

            result = json.loads(content)

            scenes = result.get("scenes", [])

            if not isinstance(scenes, list) or not scenes:
                raise ValueError(
                    "The Script Agent returned no scenes."
                )

            for index, scene in enumerate(scenes, start=1):
                scene["scene_number"] = index

                if not scene.get("video_generation_prompt"):
                    raise ValueError(
                        f"Scene {index} is missing its video prompt."
                    )

            result["duration_seconds"] = duration_seconds
            result["style"] = style
            result["target_platform"] = target_platform

            return {
                "system": "ONI",
                "agent": "Script Agent",
                "status": "success",
                "script": result
            }

        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"Groq API error: HTTP {exc.response.status_code}"
            ) from exc

        except (httpx.HTTPError, json.JSONDecodeError, KeyError) as exc:
            raise RuntimeError(
                f"Script generation failed: {str(exc)[:200]}"
            ) from exc


script_agent = ScriptAgent()


def create_video_script(
    prompt,
    duration_seconds=30,
    style="cinematic",
    target_platform="youtube"
):
    return script_agent.generate_script(
        prompt=prompt,
        duration_seconds=duration_seconds,
        style=style,
        target_platform=target_platform
    )

