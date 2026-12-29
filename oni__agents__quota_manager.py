
import os
import httpx
import psycopg

from datetime import datetime, timezone
from typing import Any, Dict, List


class QuotaManagerAgent:
    """
    ONI Universal Quota Manager.

    Reads discovered video models from Neon, evaluates
    provider verification information, and records quota
    results without assuming that public models are free.

    Unverified providers remain inactive.
    """

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")
        self.timeout = 20

    # ========================================================
    # 1. DATABASE ACCESS
    # ========================================================

    def _check_database(self):
        if not self.database_url:
            raise RuntimeError(
                "DATABASE_URL is not configured."
            )

    def get_discovered_models(self) -> List[Dict[str, Any]]:
        """
        Read discovered video models from Neon.

        The existing ai_models table is used.
        """

        self._check_database()

        models = []

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT
                        id,
                        provider,
                        model_name,
                        api_endpoint,
                        is_active,
                        supports_video
                    FROM ai_models
                    WHERE supports_video = TRUE
                    ORDER BY provider, model_name
                    """
                )

                for row in cursor.fetchall():

                    models.append({
                        "id": str(row[0]),
                        "provider": row[1],
                        "model_name": row[2],
                        "api_endpoint": row[3],
                        "is_active": row[4],
                        "supports_video": row[5]
                    })

        return models

    # ========================================================
    # 2. PROVIDER CONFIGURATION
    # ========================================================

    def get_provider_config(self, provider_name: str):
        """
        Load provider-specific verification settings.

        Environment variable convention:

        ONI_PROVIDER_<PROVIDER>_API_KEY
        ONI_PROVIDER_<PROVIDER>_QUOTA_URL
        ONI_PROVIDER_<PROVIDER>_FREE_TIER_VERIFIED

        Example:

        ONI_PROVIDER_SHOTSTACK_API_KEY

        A provider-specific adapter is required before
        a quota response can be trusted.
        """

        normalized = "".join(
            character if character.isalnum() else "_"
            for character in provider_name.upper()
        )

        return {
            "api_key": os.getenv(
                f"ONI_PROVIDER_{normalized}_API_KEY",
                ""
            ),
            "quota_url": os.getenv(
                f"ONI_PROVIDER_{normalized}_QUOTA_URL",
                ""
            ),
            "free_tier_verified": (
                os.getenv(
                    f"ONI_PROVIDER_{normalized}_FREE_TIER_VERIFIED",
                    "false"
                ).lower() == "true"
            )
        }

    # ========================================================
    # 3. PROVIDER VERIFICATION
    # ========================================================

    def check_provider(self, model: Dict[str, Any]):
        """
        Evaluate one discovered model.

        Generic quota requests are deliberately not treated
        as reliable because providers use different APIs.
        """

        provider_name = model["provider"]
        model_name = model["model_name"]

        result = {
            "model_id": model["id"],
            "provider": provider_name,
            "model_name": model_name,
            "api_access_verified": False,
            "free_tier_verified": False,
            "quota_verified": False,
            "quota_remaining": None,
            "quota_unit": None,
            "eligible": False,
            "verification_status": "unverified",
            "reason": ""
        }

        config = self.get_provider_config(provider_name)

        if not config["api_key"]:
            result["reason"] = (
                "Provider credentials are not configured. "
                "Official API access must be verified."
            )
            return result

        if not config["free_tier_verified"]:
            result["reason"] = (
                "Free-tier eligibility has not been verified."
            )
            return result

        if not config["quota_url"]:
            result["reason"] = (
                "A provider-specific quota adapter is required. "
                "No generic quota endpoint is assumed."
            )
            return result

        quota_url = config["quota_url"]

        if not quota_url.startswith("https://"):
            result["reason"] = (
                "Quota endpoint must use HTTPS."
            )
            return result

        result["reason"] = (
            "Provider configuration exists, but its "
            "provider-specific quota adapter has not "
            "been implemented or verified."
        )

        return result

    # ========================================================
    # 4. SAVE QUOTA RESULTS
    # ========================================================

    def save_quota_results(self, results):
        """
        Save actual verified quota records.

        Do not insert fake zero balances for unverified
        providers. Unverified models remain inactive.
        """

        self._check_database()

        saved = []

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:

                for result in results:

                    model_id = result.get("model_id")

                    if not model_id:
                        continue

                    eligible = bool(result.get("eligible"))

                    # Only save quota records when a real
                    # provider-specific verification exists.
                    if result.get("quota_verified"):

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
                                model_id,
                                result.get("quota_remaining"),
                                result.get("quota_unit"),
                                datetime.now(timezone.utc),
                                "oni_provider_quota_verification"
                            )
                        )

                    cursor.execute(
                        """
                        UPDATE ai_models
                        SET is_active = %s
                        WHERE id = %s
                        """,
                        (eligible, model_id)
                    )

                    saved.append({
                        "model_id": model_id,
                        "provider": result["provider"],
                        "model_name": result["model_name"],
                        "eligible": eligible
                    })

        return saved

    # ========================================================
    # 5. RANK ELIGIBLE PROVIDERS
    # ========================================================

    @staticmethod
    def rank_providers(results):
        """
        Rank only genuinely eligible providers.

        Free verified options are preferred.
        """

        eligible = [
            result for result in results
            if result.get("eligible")
            and result.get("api_access_verified")
            and result.get("free_tier_verified")
            and result.get("quota_verified")
        ]

        return sorted(
            eligible,
            key=lambda item: (
                -float(item.get("quota_remaining") or 0)
            )
        )

    # ========================================================
    # 6. MAIN EXECUTION
    # ========================================================

    def run(self):
        """
        Main ONI Quota Manager execution.
        """

        models = self.get_discovered_models()

        results = [
            self.check_provider(model)
            for model in models
        ]

        saved = self.save_quota_results(results)

        eligible = self.rank_providers(results)

        return {
            "agent": "ONI Universal Quota Manager",
            "models_found": len(models),
            "providers_checked": len(results),
            "eligible_models": len(eligible),
            "eligible_providers": eligible,
            "verification_results": results,
            "database_updates": saved,
            "checked_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "message": (
                "Quota screening completed. "
                "Unverified providers remain inactive. "
                "Provider-specific quota adapters are "
                "required for actual free-quota verification."
            )
        }


# ============================================================
# 7. GLOBAL AGENT
# ============================================================

quota_manager_agent = QuotaManagerAgent()


def check_video_quotas():
    return quota_manager_agent.run()
