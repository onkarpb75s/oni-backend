
import os
import httpx
import psycopg

from typing import Optional


class ModelDiscoveryAgent:
    """
    ONI specialist agent responsible for discovering,
    evaluating and selecting video-generation providers.
    """

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")

        # Public provider catalogue.
        # API availability and free access must be verified
        # before a provider can be selected.
        self.providers = [
            {
                "provider": "Zhipu AI",
                "model_name": "CogVideoX-Flash",
                "category": "text-to-video",
                "website": "https://open.bigmodel.cn/",
                "api_access": "verify",
                "free_tier": "verify",
                "quota_endpoint": None,
                "generation_endpoint": None
            },
            {
                "provider": "Magic Hour",
                "model_name": "Wan 2.2",
                "category": "text-to-video",
                "website": "https://magichour.ai/",
                "api_access": "verify",
                "free_tier": "limited credits",
                "quota_endpoint": None,
                "generation_endpoint": None
            }
        ]

    def discover_providers(self):
        """
        Return known candidates for further verification.
        Discovery does not imply that API access is free.
        """
        return self.providers

    def check_provider(self, provider):
        """
        Only approve providers after API access,
        free allowance and quota are verified.
        """

        return {
            "provider": provider["provider"],
            "model_name": provider["model_name"],
            "api_access_verified": False,
            "free_api_verified": False,
            "quota_verified": False,
            "eligible": False,
            "reason": "Provider API and account quota need verification."
        }

    def save_models(self):
        """
        Save discovered candidates into Neon.
        Candidates are initially inactive.
        """

        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")

        saved = []

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:

                for provider in self.providers:
                    cursor.execute(
                        """
                        INSERT INTO ai_models (
                            provider,
                            model_name,
                            api_endpoint,
                            is_active,
                            supports_video
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (provider, model_name)
                        DO UPDATE SET
                            api_endpoint = EXCLUDED.api_endpoint
                        RETURNING id, provider, model_name
                        """,
                        (
                            provider["provider"],
                            provider["model_name"],
                            provider["generation_endpoint"],
                            False,
                            True
                        )
                    )

                    row = cursor.fetchone()

                    saved.append({
                        "id": str(row[0]),
                        "provider": row[1],
                        "model_name": row[2]
                    })

        return saved

    def run(self):
        candidates = self.discover_providers()

        results = [
            self.check_provider(provider)
            for provider in candidates
        ]

        saved = self.save_models()

        return {
            "agent": "Model Discovery Agent",
            "candidates_discovered": len(candidates),
            "models_saved": len(saved),
            "eligible_models": [
                model for model in results
                if model["eligible"]
            ],
            "verification_results": results,
            "message": "Discovery completed. No unverified provider was approved."
        }


model_discovery_agent = ModelDiscoveryAgent()


def discover_video_models():
    return model_discovery_agent.run()

