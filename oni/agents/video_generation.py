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

    Future providers must implement these methods.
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
    """
    Shotstack implementation of the universal provider interface.
    """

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

    # --------------------------------------------------------
    # Internal helpers
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # Model discovery
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # Access verification
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # Model selection
    # --------------------------------------------------------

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

        # Select the first model confirmed available
        # by Shotstack for this account.
        return available_models[0]["model_id"]

    # --------------------------------------------------------
    # Cost estimation
    # --------------------------------------------------------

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

        asset = {
            "type": "video",
            "prompt": prompt.strip(),
            "model": model
        }

        payload = {
            "asset": asset,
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

    # --------------------------------------------------------
    # Generation cost and approval
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # Submit video generation and render
    # --------------------------------------------------------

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

            # Get the actual credit estimate before generation.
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

        # Stop if paid generation is not approved
        # or the estimated credit budget is exceeded.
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

    # --------------------------------------------------------
    # Render status
    # --------------------------------------------------------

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

class MagicHourProviderAdapter(VideoProviderAdapter):

    provider_name = "magic_hour"

    def discover_models(self):

        return {
            "provider": self.provider_name,
            "status": "available",
            "models": ["ltx-2.5"],
            "note": "Models require account and quota verification."
        }

    def check_access(self):

        try:
            balance = check_magic_hour_balance()

            return {
                "provider": self.provider_name,
                "status": "available",
                "balance": balance
            }

        except Exception as exc:
            return {
                "provider": self.provider_name,
                "status": "error",
                "error": str(exc)
            }

    def estimate_cost(
        self,
        prompt: str,
        model: str,
        duration_seconds: int
    ):

        return estimate_magic_hour_video_cost(
            prompt=prompt,
            duration_seconds=duration_seconds,
            model=model or "ltx-2.5",
            resolution="480p",
            audio=False
        )

    def submit_generation(
        self,
        scenes,
        model=None,
        resolution="480p"
    ):

        # Safety: estimate only. Do not spend credits.
        total_duration = sum(
            int(scene.get("duration_seconds", 0))
            for scene in scenes
        )

        combined_prompt = "\n".join(
            scene.get("prompt", "")
            or scene.get("video_generation_prompt", "")
            for scene in scenes
        )

        estimate = self.estimate_cost(
            prompt=combined_prompt,
            model=model or "ltx-2.5",
            duration_seconds=total_duration
        )

        return {
            "provider": self.provider_name,
            "status": "approval_required",
            "generation_started": False,
            "estimated_cost": estimate,
            "message": (
                "Generation has not started. "
                "Explicit approval is required."
            )
        }

    def get_generation_status(self, job_id):

        return check_magic_hour_video_status(job_id)


# ============================================================
# 4. UNIVERSAL PROVIDER REGISTRY
# ============================================================
class VideoProviderRegistry:
    """
    Registers and manages all video generation providers.

    Add future providers here without changing ONI's
    main generation workflow.
    """

    def __init__(self):

        self.providers = {}

    def register(
        self,
        adapter: VideoProviderAdapter
    ):

        self.providers[adapter.provider_name.lower()] = adapter

    def get_provider(
        self,
        provider_name: str
    ) -> VideoProviderAdapter:

        provider = self.providers.get(
            provider_name.lower()
        )

        if not provider:

            raise ValueError(
                f"Video provider '{provider_name}' "
                "is not registered."
            )

        return provider

    def list_providers(self):

        return list(self.providers.keys())

    def discover_all_models(self):

        results = []

        for name, provider in self.providers.items():

            try:

                result = provider.discover_models()

                results.append(result)

            except Exception as exc:

                results.append({
                    "provider": name,
                    "status": "error",
                    "error": str(exc)
                })

        return {
            "providers_checked": len(self.providers),
            "results": results
        }

    def check_all_access(self):

        results = []

        for name, provider in self.providers.items():

            results.append(
                provider.check_access()
            )

        return {
            "providers_checked": len(self.providers),
            "results": results
        }


# ============================================================
# 5. ONI VIDEO GENERATION AGENT
# ============================================================

class VideoGenerationAgent:
    """
    ONI's universal video generation agent.

    ONI selects a registered provider and delegates
    the generation task to its adapter.
    """

    def __init__(self):

        self.registry = VideoProviderRegistry()

        # Register the first provider.
        self.registry.register(
            ShotstackAdapter()
        )
        self.registry.register(
            MagicHourProviderAdapter()
        )

    def discover_models(self):

        return self.registry.discover_all_models()

    def check_providers(self):

        return self.registry.check_all_access()

    def available_providers(self):

        return self.registry.list_providers()

    def generate_from_script(
        self,
        script_result: Dict[str, Any],
        requested_model: Optional[str] = None,
        provider_name: str = "shotstack",
        resolution: str = "hd"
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

        provider = self.registry.get_provider(
            provider_name
        )

        return provider.submit_generation(
            scenes=scenes,
            model=requested_model,
            resolution=resolution
        )

    def generate(
        self,
        prompt: str,
        provider: Optional[Dict[str, Any]] = None
    ):

        provider = provider or {}

        provider_name = provider.get(
            "provider",
            "shotstack"
        )

        model = provider.get("model")

        duration = provider.get(
            "duration_seconds",
            5
        )

        adapter = self.registry.get_provider(
            provider_name
        )

        return adapter.submit_generation(
            scenes=[{
                "video_generation_prompt": prompt,
                "duration_seconds": duration
            }],
            model=model,
            resolution=provider.get("resolution", "hd")
        )

    def check_status(
        self,
        render_id: str,
        provider_name: str = "shotstack"
    ):

        provider = self.registry.get_provider(
            provider_name
        )

        return provider.get_generation_status(
            render_id
        )


# ============================================================
# 6. GLOBAL ONI AGENT
# ============================================================

video_generation_agent = VideoGenerationAgent()


# ============================================================
# 7. PUBLIC FUNCTIONS FOR MAIN.PY AND LANGGRAPH
# ============================================================

def discover_video_generation_models():

    return video_generation_agent.discover_models()


def check_video_generation_providers():

    return video_generation_agent.check_providers()


def list_video_generation_providers():

    return video_generation_agent.available_providers()


def generate_video_from_script(
    script_result,
    requested_model=None,
    provider_name="shotstack",
    resolution="hd"
):

    return video_generation_agent.generate_from_script(
        script_result=script_result,
        requested_model=requested_model,
        provider_name=provider_name,
        resolution=resolution
    )


def generate_video(
    prompt,
    provider=None
):

    return video_generation_agent.generate(
        prompt=prompt,
        provider=provider
    )


def check_video_generation_status(
    render_id,
    provider_name="shotstack"
):

    return video_generation_agent.check_status(
        render_id=render_id,
        provider_name=provider_name
    )
