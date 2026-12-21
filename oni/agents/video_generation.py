import os
import uuid
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

import httpx

from oni.agents.magic_hour import (
    check_magic_hour_balance,
    estimate_magic_hour_video_cost,
    check_magic_hour_video_status
)


# ============================================================
# 1. CONFIGURATION
# ============================================================

REQUEST_TIMEOUT = 45

SHOTSTACK_API_KEY = os.getenv("SHOTSTACK_API_KEY", "")

SHOTSTACK_ENV = os.getenv(
    "SHOTSTACK_ENV",
    "stage"
).strip().lower()

# Paid AI generation is disabled unless explicitly enabled.
ONI_ALLOW_PAID_GENERATION = (
    os.getenv("ONI_ALLOW_PAID_GENERATION", "false").lower()
    == "true"
)

# Maximum Shotstack credits allowed per complete video.
# 0 means no credit budget has been configured.
ONI_MAX_SHOTSTACK_CREDITS_PER_VIDEO = float(
    os.getenv("ONI_MAX_SHOTSTACK_CREDITS_PER_VIDEO", "0")
)


# ============================================================
# 2. COMMON PROVIDER INTERFACE
# ============================================================

class VideoProviderAdapter(ABC):
    """
    Common interface for every video generation provider.
    """

    provider_name = "unknown"

    @abstractmethod
    def discover_models(self) -> Dict[str, Any]:
        pass

    @abstractmethod
    def check_access(self) -> Dict[str, Any]:
        pass

    @abstractmethod
    def estimate_cost(
        self,
        prompt: str,
        model: str,
        duration_seconds: int
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def submit_generation(
        self,
        scenes: List[Dict[str, Any]],
        model: Optional[str] = None,
        resolution: str = "hd"
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def get_generation_status(
        self,
        job_id: str
    ) -> Dict[str, Any]:
        pass


# ============================================================
# 3. SHOTSTACK PROVIDER ADAPTER
# ============================================================

class ShotstackAdapter(VideoProviderAdapter):

    provider_name = "shotstack"

    def __init__(self):

        self.api_key = SHOTSTACK_API_KEY
        self.environment = SHOTSTACK_ENV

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

    def _request(
        self,
        method: str,
        endpoint: str,
        **kwargs
    ):

        self._check_configuration()

        try:
            response = httpx.request(
                method=method,
                url=f"{self.base_url}{endpoint}",
                headers=self.headers,
                timeout=REQUEST_TIMEOUT,
                **kwargs
            )

            response.raise_for_status()

            if not response.content:
                return {}

            return response.json()

        except httpx.HTTPStatusError as exc:

            try:
                error_data = exc.response.json()
            except Exception:
                error_data = exc.response.text[:500]

            raise RuntimeError(
                f"Shotstack API error "
                f"({exc.response.status_code}): "
                f"{error_data}"
            ) from exc

        except httpx.RequestError as exc:

            raise RuntimeError(
                f"Shotstack connection failed: {str(exc)}"
            ) from exc

    @staticmethod
    def _response_data(data):

        if not isinstance(data, dict):
            return data

        return data.get("response", data)

    def discover_models(self):

        raw = self._request(
            "GET",
            "/models",
            params={"expand": "options"}
        )

        data = self._response_data(raw)

        if isinstance(data, dict):
            models = data.get("models", [])
        elif isinstance(data, list):
            models = data
        else:
            models = []

        normalized = []

        for model in models:

            if not isinstance(model, dict):
                continue

            if model.get("type") != "video":
                continue

            normalized.append({
                "provider": self.provider_name,
                "model_id": model.get("model"),
                "name": model.get("name"),
                "description": model.get("description"),
                "modality": "video",
                "available": model.get("available") is True,
                "unavailable_reason": model.get(
                    "unavailableReason"
                ),
                "options": model.get("options", {})
            })

        available = [
            model for model in normalized
            if model["available"]
        ]

        return {
            "provider": self.provider_name,
            "environment": self.environment,
            "models_found": len(normalized),
            "available_count": len(available),
            "available_models": available,
            "models": normalized
        }

    def check_access(self):

        try:
            result = self.discover_models()

            return {
                "provider": self.provider_name,
                "configured": True,
                "connected": True,
                "available_video_models": (
                    result["available_count"]
                ),
                "status": "connected"
            }

        except Exception as exc:

            return {
                "provider": self.provider_name,
                "configured": bool(self.api_key),
                "connected": False,
                "status": "error",
                "error": str(exc)
            }

    def select_video_model(
        self,
        requested_model=None
    ) -> str:

        discovery = self.discover_models()
        available_models = discovery["available_models"]

        if not available_models:
            raise ValueError(
                "No available Shotstack video models found."
            )

        if requested_model:

            for model in available_models:

                if model["model_id"] == requested_model:
                    return model["model_id"]

            raise ValueError(
                f"Requested Shotstack model is not available: "
                f"{requested_model}"
            )

        return available_models[0]["model_id"]

    def estimate_cost(
        self,
        prompt: str,
        model: str,
        duration_seconds: int
    ) -> Dict[str, Any]:

        if not prompt or len(prompt.strip()) < 5:
            raise ValueError(
                "A valid video generation prompt is required."
            )

        if duration_seconds < 1 or duration_seconds > 30:
            raise ValueError(
                "Scene duration must be between 1 and 30 seconds."
            )

        payload = {
            "asset": {
                "type": "video",
                "prompt": prompt.strip(),
                "model": model
            },
            "length": duration_seconds
        }

        raw = self._request(
            "POST",
            "/generate/quote",
            json=payload
        )

        quote = self._response_data(raw)

        if not isinstance(quote, dict):
            raise RuntimeError(
                "Unexpected Shotstack quote response."
            )

        credits = quote.get("credits")

        if credits is None:
            raise RuntimeError(
                "Shotstack did not return a credit estimate."
            )

        return {
            "provider": self.provider_name,
            "model": model,
            "duration_seconds": duration_seconds,
            "estimated_credits": float(credits),
            "currency": "Shotstack credits",
            "ceiling": quote.get("ceiling"),
            "quote": quote
        }

    def _check_generation_budget(
        self,
        total_credits: float
    ):

        if not ONI_ALLOW_PAID_GENERATION:
            raise PermissionError(
                "Generation blocked. Paid AI generation is "
                "disabled. Enable ONI_ALLOW_PAID_GENERATION "
                "only after reviewing the quote."
            )

        if ONI_MAX_SHOTSTACK_CREDITS_PER_VIDEO <= 0:
            raise PermissionError(
                "Generation blocked. Configure "
                "ONI_MAX_SHOTSTACK_CREDITS_PER_VIDEO "
                "before allowing generation."
            )

        if total_credits > ONI_MAX_SHOTSTACK_CREDITS_PER_VIDEO:
            raise PermissionError(
                "Generation blocked. Estimated cost of "
                f"{total_credits} credits exceeds the configured "
                "per-video budget of "
                f"{ONI_MAX_SHOTSTACK_CREDITS_PER_VIDEO} credits."
            )

    def submit_generation(
        self,
        scenes: List[Dict[str, Any]],
        model: Optional[str] = None,
        resolution: str = "hd"
    ) -> Dict[str, Any]:

        if not isinstance(scenes, list) or not scenes:
            raise ValueError(
                "At least one video scene is required."
            )

        selected_model = self.select_video_model(model)

        clips = []
        estimates = []

        current_start = 0
        total_credits = 0.0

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

            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError(
                    f"Scene {index + 1} has no valid prompt."
                )

            try:
                duration = int(duration)
            except (TypeError, ValueError):
                raise ValueError(
                    f"Scene {index + 1} has an invalid duration."
                )

            estimate = self.estimate_cost(
                prompt=prompt,
                model=selected_model,
                duration_seconds=duration
            )

            credits = estimate["estimated_credits"]
            total_credits += credits

            estimates.append({
                "scene": index + 1,
                **estimate
            })

            clips.append({
                "asset": {
                    "type": "video",
                    "prompt": prompt.strip(),
                    "model": selected_model
                },
                "start": current_start,
                "length": duration
            })

            current_start += duration

        self._check_generation_budget(total_credits)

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

        raw = self._request(
            "POST",
            "/render",
            json=edit_payload
        )

        result = self._response_data(raw)
        render_id = result.get("id")

        if not render_id:
            raise RuntimeError(
                "Shotstack did not return a render ID."
            )

        return {
            "provider": self.provider_name,
            "model": selected_model,
            "render_id": render_id,
            "status": "queued",
            "environment": self.environment,
            "scene_count": len(clips),
            "total_duration_seconds": current_start,
            "estimated_credits": total_credits,
            "currency": "Shotstack credits",
            "generation_estimates": estimates,
            "message": "Video render successfully queued."
        }

    def get_generation_status(
        self,
        job_id: str
    ) -> Dict[str, Any]:

        if not job_id:
            raise ValueError("A render ID is required.")

        raw = self._request(
            "GET",
            f"/render/{job_id}"
        )

        result = self._response_data(raw)

        return {
            "provider": self.provider_name,
            "render_id": job_id,
            "status": result.get("status", "unknown"),
            "video_url": result.get("url"),
            "error": result.get("error"),
            "response": result
        }
