
import os
import httpx


class ShotstackAdapter:
    """
    Shotstack integration for ONI.

    Discovers available video models, estimates generation
    costs, submits renders and checks render status.
    """

    def __init__(self):
        self.api_key = os.getenv("SHOTSTACK_API_KEY", "")

        # Stage is the default to avoid accidentally using
        # production rendering credits.
        self.environment = os.getenv(
            "SHOTSTACK_ENV", "stage"
        ).strip().lower()

        if self.environment not in ("stage", "v1"):
            raise ValueError(
                "SHOTSTACK_ENV must be stage or v1."
            )

        self.base_url = (
            "https://api.shotstack.io/edit/"
            + self.environment
        )

        self.headers = {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json"
        }

    def _check_configuration(self):
        if not self.api_key:
            raise RuntimeError(
                "SHOTSTACK_API_KEY is not configured."
            )

    def _response_data(self, response):
        data = response.json()

        if isinstance(data, dict):
            return data.get("response", data)

        return data

    def discover_video_models(self):
        self._check_configuration()

        response = httpx.get(
            f"{self.base_url}/models",
            headers=self.headers,
            params={"expand": "options"},
            timeout=30
        )

        response.raise_for_status()

        data = self._response_data(response)

        if isinstance(data, dict):
            models = data.get("models", [])
        elif isinstance(data, list):
            models = data
        else:
            models = []

        video_models = []

        for model in models:
            if not isinstance(model, dict):
                continue

            if model.get("type") != "video":
                continue

            video_models.append({
                "provider": "Shotstack",
                "model": model.get("model"),
                "name": model.get("name"),
                "description": model.get("description"),
                "available": model.get("available", False),
                "unavailable_reason": model.get(
                    "unavailableReason"
                ),
                "options": model.get("options", {})
            })

        return {
            "provider": "Shotstack",
            "environment": self.environment,
            "models_found": len(video_models),
            "available_models": [
                model for model in video_models
                if model["available"]
            ],
            "models": video_models
         }
        def select_video_model(self, requested_model=None):
        models = self.discover_video_models()

        available_models = [
            model for model in models
            if model.get("available") is True
        ]

        if not available_models:
            raise ValueError(
                "No available Shotstack video models found."
            )

        if requested_model:
            for model in available_models:
                model_id = (
                    model.get("id")
                    or model.get("model")
                    or model.get("name")
                )

                if model_id == requested_model:
                    return requested_model

        selected = available_models[0]

        return (
            selected.get("id")
            or selected.get("model")
            or selected.get("name")
        )
    def estimate_generation_cost(
        self,
        prompt,
        model,
        duration_seconds=5
    ):
        self._check_configuration()

        if not prompt or len(prompt.strip()) < 5:
            raise ValueError("A valid scene prompt is required.")

        payload = {
            "asset": {
                "type": "video",
                "prompt": prompt.strip(),
                "model": self.select_video_model(model)
            },
            "length": duration_seconds
        }

        response = httpx.post(
            f"{self.base_url}/generate/quote",
            headers=self.headers,
            json=payload,
            timeout=30
        )

        response.raise_for_status()

        return self._response_data(response)

    def submit_render(
        self,
        scenes,
        requested_model=None,
        resolution="720"
    ):
        self._check_configuration()

        if not scenes or not isinstance(scenes, list):
            raise ValueError(
                "At least one video scene is required."
            )

        selected_model = self.select_video_model(
            requested_model
        )

        model_id = selected_model["model"]

        clips = []
        quotes = []
        current_start = 0

        for index, scene in enumerate(scenes):
            if isinstance(scene, str):
                prompt = scene
                duration = 5
            elif isinstance(scene, dict):
                prompt = (
                    scene.get("video_generation_prompt")
                    or scene.get("video_prompt")
                    or scene.get("visual_prompt")
                    or scene.get("prompt")
                )

                duration = scene.get(
                    "duration_seconds",
                    scene.get("duration", 5)
                )
            else:
                raise ValueError(
                    f"Invalid scene format at index {index}."
                )

            if not prompt:
                raise ValueError(
                    f"Scene {index + 1} has no video prompt."
                )

            duration = int(duration)

            if duration < 1 or duration > 30:
                raise ValueError(
                    "Each scene duration must be between "
                    "1 and 30 seconds."
                )

            quote = self.estimate_generation_cost(
                prompt=prompt,
                model=model_id,
                duration_seconds=duration
            )

            quotes.append({
                "scene": index + 1,
                "duration_seconds": duration,
                "estimate": quote
            })

            clips.append({
                "asset": {
                    "type": "video",
                    "prompt": prompt,
                    "model": model_id
                },
                "start": current_start,
                "length": duration
            })

            current_start += duration

        edit_payload = {
            "timeline": {
                "tracks": [
                    {
                        "clips": clips
                    }
                ]
            },
            "output": {
                "format": "mp4",
                "resolution": resolution
            }
        }

        response = httpx.post(
            f"{self.base_url}/render",
            headers=self.headers,
            json=edit_payload,
            timeout=30
        )

        response.raise_for_status()

        result = self._response_data(response)

        render_id = result.get("id")

        if not render_id:
            raise RuntimeError(
                "Shotstack did not return a render ID."
            )

        return {
            "provider": "Shotstack",
            "model": model_id,
            "render_id": render_id,
            "status": "queued",
            "environment": self.environment,
            "total_duration_seconds": current_start,
            "scene_count": len(clips),
            "generation_estimates": quotes,
            "message": "Video render successfully queued."
        }

    def check_render_status(self, render_id):
        self._check_configuration()

        if not render_id:
            raise ValueError("A render ID is required.")

        response = httpx.get(
            f"{self.base_url}/render/{render_id}",
            headers=self.headers,
            timeout=30
        )

        response.raise_for_status()

        result = self._response_data(response)

        return {
            "provider": "Shotstack",
            "render_id": render_id,
            "status": result.get("status", "unknown"),
            "video_url": result.get("url"),
            "error": result.get("error"),
            "response": result
        }


class VideoGenerationAgent:
    """
    ONI Video Generation Agent.

    Uses Shotstack as a configurable generation provider.
    """

    def __init__(self):
        self.shotstack = ShotstackAdapter()

    def discover_models(self):
        return self.shotstack.discover_video_models()

    def generate_from_script(
        self,
        script_result,
        requested_model=None
    ):
        if not isinstance(script_result, dict):
            raise ValueError(
                "Script result must be a dictionary."
            )

        scenes = script_result.get("scenes", [])

        if not scenes:
            raise ValueError(
                "The script does not contain any scenes."
            )

        return self.shotstack.submit_render(
            scenes=scenes,
            requested_model=requested_model
        )

    def generate(self, prompt, provider=None):
        provider = provider or {}

        model = provider.get("model")

        return self.shotstack.submit_render(
            scenes=[{
                "video_generation_prompt": prompt,
                "duration_seconds": provider.get(
                    "duration_seconds", 5
                )
            }],
            requested_model=model
        )

    def check_status(self, render_id):
        return self.shotstack.check_render_status(
            render_id
        )


video_generation_agent = VideoGenerationAgent()


def discover_video_generation_models():
    return video_generation_agent.discover_models()


def generate_video_from_script(
    script_result,
    requested_model=None
):
    return video_generation_agent.generate_from_script(
        script_result,
        requested_model
    )


def check_video_generation_status(render_id):
    return video_generation_agent.check_status(render_id)
