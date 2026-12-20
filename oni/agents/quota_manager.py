import json
import os
import json
import httpx
import psycopg

from datetime import datetime, timezone


class QuotaManagerAgent:
    """
    ONI agent responsible for checking video-provider
    API readiness and recording verified quota information.

    A provider is eligible only when API access, free-tier
    status and remaining quota are explicitly verified.
    """

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")

        # Provider configurations are supplied through an
        # environment variable. Never hardcode API keys here.
        raw_config = os.getenv("ONI_VIDEO_PROVIDERS_JSON", "[]")

        try:
            self.providers = json.loads(raw_config)
        except json.JSONDecodeError:
            self.providers = []

    def check_provider(self, provider):
        provider_name = provider.get("provider", "Unknown")
        model_name = provider.get("model_name", "Unknown")

        api_endpoint = provider.get("api_endpoint")
        quota_endpoint = provider.get("quota_endpoint")
        api_key_env = provider.get("api_key_env")
        free_tier_verified = provider.get(
            "free_tier_verified", False
        )

        result = {
            "provider": provider_name,
            "model_name": model_name,
            "api_access_verified": False,
            "free_tier_verified": bool(free_tier_verified),
            "quota_verified": False,
            "quota_remaining": None,
            "quota_unit": None,
            "eligible": False,
            "reason": ""
        }

        if not api_endpoint or not quota_endpoint:
            result["reason"] = (
                "API or quota endpoint is not configured."
            )
            return result

        if not api_endpoint.startswith("https://"):
            result["reason"] = "API endpoint must use HTTPS."
            return result

        if not quota_endpoint.startswith("https://"):
            result["reason"] = "Quota endpoint must use HTTPS."
            return result

        api_key = os.getenv(api_key_env, "") if api_key_env else ""

        if not api_key:
            result["reason"] = (
                "Provider API credentials are not configured."
            )
            return result

        try:
            response = httpx.get(
                quota_endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Accept": "application/json"
                },
                timeout=15
            )

            response.raise_for_status()
            data = response.json()

            # These are standard field names. Providers with
            # different response formats need their own adapter.
            remaining = data.get("quota_remaining")
            unit = data.get("quota_unit")

            if remaining is None:
                result["reason"] = (
                    "Quota endpoint responded, but remaining "
                    "quota could not be identified."
                )
                return result

            remaining = float(remaining)

            result["api_access_verified"] = True
            result["quota_verified"] = True
            result["quota_remaining"] = remaining
            result["quota_unit"] = unit

            if not free_tier_verified:
                result["reason"] = (
                    "Quota found, but free API eligibility "
                    "has not been verified."
                )
                return result

            if remaining <= 0:
                result["reason"] = "No remaining quota."
                return result

            result["eligible"] = True
            result["reason"] = (
                "API access, free-tier status and remaining "
                "quota verified."
            )

        except (httpx.HTTPError, ValueError, TypeError) as exc:
            result["reason"] = (
                f"Quota verification failed: {str(exc)[:150]}"
            )

        return result

    def save_quota_results(self, results):
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        saved = []

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:

                for result in results:
                    cursor.execute(
                        """
                        SELECT id
                        FROM ai_models
                        WHERE provider = %s
                          AND model_name = %s
                        LIMIT 1
                        """,
                        (
                            result["provider"],
                            result["model_name"]
                        )
                    )

                    model = cursor.fetchone()

                    if not model:
                        continue

                    cursor.execute(
                        """
                        INSERT INTO model_quotas (
                            model_id,
                            quota_remaining,
                            quota_unit,
                            checked_at,
                            check_method
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            model[0],
                            result["quota_remaining"],
                            result["quota_unit"],
                            datetime.now(timezone.utc),
                            "quota_manager_agent"
                        )
                    )

                    cursor.execute(
                        """
                        UPDATE ai_models
                        SET is_active = %s
                        WHERE id = %s
                        """,
                        (
                            result["eligible"],
                            model[0]
                        )
                    )

                    saved.append({
                        "provider": result["provider"],
                        "model_name": result["model_name"],
                        "eligible": result["eligible"]
                    })

        return saved

    def run(self):
        results = [
            self.check_provider(provider)
            for provider in self.providers
        ]

        saved = self.save_quota_results(results)

        return {
            "agent": "Quota Manager Agent",
            "providers_checked": len(results),
            "eligible_providers": [
                result for result in results
                if result["eligible"]
            ],
            "verification_results": results,
            "database_updates": saved,
            "checked_at": datetime.now(
                timezone.utc
            ).isoformat()
        }


quota_manager_agent = QuotaManagerAgent()


def check_video_quotas():
    return quota_manager_agent.run()

