
import os
import httpx
from typing import Any, Dict, Optional


class MagicHourAdapter:
    """
    ONI integration for Magic Hour.

    Supports:
    - Account credit balance
    - Video cost estimates
    - Text-to-video submission
    - Asynchronous project status checks

    Generation always requires explicit approval.
    """

    BASE_URL = "https://api.magichour.ai"

    def __init__(self):
        self.api_key = os.getenv("MAGIC_HOUR_API_KEY", "")
        self.timeout = 45

    def _headers(self):
        if not self.api_key:
            raise RuntimeError(
                "MAGIC_HOUR_API_KEY is not configured."
            )

        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        }

    def _request(
        self,
        method,
        endpoint,
        payload=None,
        params=None
    ):
        response = httpx.request(
            method=method,
            url=f"{self.BASE_URL}{endpoint}",
            headers=self._headers(),
            json=payload,
            params=params,
            timeout=self.timeout
        )

        response.raise_for_status()

        if not response.content:
            return {}

        return response.json()

    # --------------------------------------------------
    # 1. ACCOUNT BALANCE
    # --------------------------------------------------

    def get_account_balance(self) -> Dict[str, Any]:

        data = self._request(
            "GET",
            "/v1/account"
        )

        account = data.get("account", data)

        credits = data.get(
            "credits_available",
            account.get(
                "credits",
                account.get("available_credits")
            )
        )

        return {
            "provider": "Magic Hour",
            "account": data,
            "credits_available": credits,
            "status": "balance_checked"
        }

    # --------------------------------------------------
    # 2. VIDEO COST ESTIMATE
    # --------------------------------------------------

    def estimate_cost(
        self,
        prompt: str,
        duration_seconds: int = 5,
        model: str = "ltx-2.5",
        resolution: str = "480p",
        audio: bool = False
    ) -> Dict[str, Any]:

        if not prompt or not prompt.strip():
            raise ValueError("Video prompt cannot be empty.")

        if not isinstance(duration_seconds, int):
            raise ValueError("Duration must be an integer.")

        if not 1 <= duration_seconds <= 60:
            raise ValueError(
                "Duration must be between 1 and 60 seconds."
            )

        params = {
            "tool": "text-to-video",
            "end_seconds": duration_seconds,
            "model": model,
            "resolution": resolution,
            "audio": str(audio).lower()
        }

        data = self._request(
            "GET",
            "/v1/estimate/video",
            params=params
        )

        estimated_credits = data.get("estimated_credits")

        if estimated_credits is None:
            raise RuntimeError(
                "Magic Hour did not return estimated_credits. "
                "Generation must remain blocked."
            )

        return {
            "provider": "Magic Hour",
            "model": model,
            "duration_seconds": duration_seconds,
            "resolution": resolution,
            "audio": audio,
            "estimated_credits": estimated_credits,
            "estimate": data,
            "generation_started": False,
            "status": "estimate_success"
        }

    # --------------------------------------------------
    # 3. VIDEO GENERATION
    # --------------------------------------------------

    def generate_video(
        self,
        prompt: str,
        duration_seconds: int = 5,
        model: str = "ltx-2.5",
        resolution: str = "480p",
        audio: bool = False,
        confirm_generation: bool = False,
        maximum_credits: Optional[float] = None
    ) -> Dict[str, Any]:

        if confirm_generation is not True:
            return {
                "provider": "Magic Hour",
                "status": "approval_required",
                "message": (
                    "Explicit generation approval is required."
                ),
                "generation_started": False
            }

        if not prompt or not prompt.strip():
            raise ValueError("Video prompt cannot be empty.")

        if not isinstance(duration_seconds, int):
            raise ValueError("Duration must be an integer.")

        if not 1 <= duration_seconds <= 60:
            raise ValueError(
                "Duration must be between 1 and 60 seconds."
            )

        # Check available account credits.
        balance_result = self.get_account_balance()

        available = balance_result.get("credits_available")

        if available is None:
            raise RuntimeError(
                "Could not verify available credits. "
                "Generation blocked."
            )

        available = float(available)

        # Estimate cost before submitting.
        estimate_result = self.estimate_cost(
            prompt=prompt,
            duration_seconds=duration_seconds,
            model=model,
            resolution=resolution,
            audio=audio
        )

        estimated_credits = float(
            estimate_result["estimated_credits"]
        )

        # Enforce an optional per-video budget.
        if maximum_credits is not None:

            if estimated_credits > maximum_credits:
                return {
                    "provider": "Magic Hour",
                    "status": "budget_exceeded",
                    "estimated_credits": estimated_credits,
                    "maximum_credits": maximum_credits,
                    "generation_started": False
                }

        # Never submit if the account cannot cover the estimate.
        if estimated_credits > available:
            return {
                "provider": "Magic Hour",
                "status": "insufficient_credits",
                "available_credits": available,
                "estimated_credits": estimated_credits,
                "generation_started": False
            }

        payload = {
            "name": "ONI AI Video Factory",
            "end_seconds": duration_seconds,
            "aspect_ratio": "16:9",
            "resolution": resolution,
            "model": model,
            "audio": audio,
            "style": {
                "prompt": prompt
            }
        }

        data = self._request(
            "POST",
            "/v1/text-to-video",
            payload=payload
        )

        return {
            "provider": "Magic Hour",
            "status": "submitted",
            "project_id": data.get("id"),
            "credits_charged": data.get("credits_charged"),
            "estimated_credits": estimated_credits,
            "available_credits_before_generation": available,
            "generation_started": True,
            "response": data
        }

    # --------------------------------------------------
    # 4. CHECK VIDEO STATUS
    # --------------------------------------------------

    def get_generation_status(
        self,
        project_id: str
    ) -> Dict[str, Any]:

        if not project_id:
            raise ValueError("Project ID is required.")

        data = self._request(
            "GET",
            f"/v1/video-projects/{project_id}"
        )

        return {
            "provider": "Magic Hour",
            "project_id": project_id,
            "status": data.get("status", "unknown"),
            "result": data
        }


# ------------------------------------------------------
# GLOBAL ADAPTER
# ------------------------------------------------------

magic_hour_adapter = MagicHourAdapter()


# ------------------------------------------------------
# PUBLIC FUNCTIONS FOR ONI
# ------------------------------------------------------

def check_magic_hour_balance():
    return magic_hour_adapter.get_account_balance()


def estimate_magic_hour_video_cost(
    prompt,
    duration_seconds=5,
    model="ltx-2.5",
    resolution="480p",
    audio=False
):
    return magic_hour_adapter.estimate_cost(
        prompt=prompt,
        duration_seconds=duration_seconds,
        model=model,
        resolution=resolution,
        audio=audio
    )


def generate_magic_hour_video(
    prompt,
    duration_seconds=5,
    model="ltx-2.5",
    resolution="480p",
    audio=False,
    confirm_generation=False,
    maximum_credits=None
):
    return magic_hour_adapter.generate_video(
        prompt=prompt,
        duration_seconds=duration_seconds,
        model=model,
        resolution=resolution,
        audio=audio,
        confirm_generation=confirm_generation,
        maximum_credits=maximum_credits
    )


def check_magic_hour_video_status(project_id):
    return magic_hour_adapter.get_generation_status(
        project_id
    )
