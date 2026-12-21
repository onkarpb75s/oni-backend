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
