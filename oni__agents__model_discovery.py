
import os
import httpx
import psycopg

from typing import Optional


class ModelDiscoveryAgent:
    """
    ONI Model Discovery Agent.

    Searches public model catalogues and API project directories.
    Discovered entries are leads, not automatically approved APIs.
    Free access and account quota must be verified separately.
    """

    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "")
        self.timeout = 20.0

        self.providers = [
            {
                "provider": "Zhipu AI",
                "model_name": "CogVideoX-Flash",
                "category": "text-to-video",
                "website": "https://open.bigmodel.cn/",
                "api_endpoint": None,
                "api_access": "unverified",
                "free_tier": "unverified",
                "source": "curated_candidate"
            },
            {
                "provider": "Magic Hour",
                "model_name": "Wan 2.2",
                "category": "text-to-video",
                "website": "https://magichour.ai/",
                "api_endpoint": None,
                "api_access": "unverified",
                "free_tier": "unverified",
                "source": "curated_candidate"
            }
        ]

    def _get_json(self, url, params=None, headers=None):
        """Safely retrieve JSON from a public catalogue."""

        try:
            response = httpx.get(
                url,
                params=params,
                headers=headers,
                timeout=self.timeout,
                follow_redirects=True
            )
            response.raise_for_status()
            return response.json(), None

        except Exception as exc:
            return None, str(exc)

    def discover_huggingface_models(self):
        """
        Search Hugging Face's public model catalogue.

        Catalogue results do not guarantee an inference API,
        free generation or available account quota.
        """

        discovered = []
        errors = []

        searches = [
            "text-to-video",
            "image-to-video"
        ]

        for task in searches:
            data, error = self._get_json(
                "https://huggingface.co/api/models",
                params={
                    "pipeline_tag": task,
                    "limit": 20,
                    "sort": "downloads",
                    "direction": -1
                }
            )

            if error:
                errors.append({
                    "source": "Hugging Face",
                    "task": task,
                    "error": error
                })
                continue

            if not isinstance(data, list):
                continue

            for model in data:
                model_id = model.get("id")

                if not model_id:
                    continue

                discovered.append({
                    "provider": "Hugging Face Hub",
                    "model_name": model_id,
                    "category": task,
                    "website": (
                        "https://huggingface.co/"
                        + model_id
                    ),
                    "api_endpoint": None,
                    "api_access": "unverified",
                    "free_tier": "unverified",
                    "source": "huggingface_catalogue"
                })

        return discovered, errors

    def discover_github_projects(self):
        """
        Search public GitHub repositories for video-generation
        API projects. These are research leads, not verified APIs.
        """

        discovered = []
        errors = []

        queries = [
            "video generation API",
            "text to video API"
        ]

        for query in queries:
            data, error = self._get_json(
                "https://api.github.com/search/repositories",
                params={
                    "q": query,
                    "sort": "updated",
                    "per_page": 10
                },
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "ONI-Model-Discovery"
                }
            )

            if error:
                errors.append({
                    "source": "GitHub",
                    "query": query,
                    "error": error
                })
                continue

            for repo in data.get("items", []):
                name = repo.get("full_name")

                if not name:
                    continue

                discovered.append({
                    "provider": "GitHub Project Lead",
                    "model_name": name,
                    "category": "video-generation-api-project",
                    "website": repo.get("html_url"),
                    "api_endpoint": None,
                    "api_access": "unverified",
                    "free_tier": "unverified",
                    "source": "github_repository"
                })

        return discovered, errors

    def discover_providers(self):
        """Combine curated candidates and public catalogue results."""

        candidates = list(self.providers)
        errors = []

        hf_models, hf_errors = self.discover_huggingface_models()
        github_projects, github_errors = (
            self.discover_github_projects()
        )

        candidates.extend(hf_models)
        candidates.extend(github_projects)

        errors.extend(hf_errors)
        errors.extend(github_errors)

        # Remove duplicate provider/model combinations.
        unique = {}

        for item in candidates:
            key = (
                item["provider"].lower(),
                item["model_name"].lower()
            )
            unique[key] = item

        return list(unique.values()), errors

    def check_provider(self, provider):
        """
        Never approve a provider just because it appears
        in a public catalogue.

        A provider requires official API verification,
        account access and a confirmed free quota.
        """

        return {
            "provider": provider["provider"],
            "model_name": provider["model_name"],
            "source": provider.get("source"),
            "website": provider.get("website"),
            "api_access_verified": False,
            "free_api_verified": False,
            "quota_verified": False,
            "eligible": False,
            "reason": (
                "Discovered candidate. Official API access, "
                "pricing and account quota still need verification."
            )
        }

    def save_models(self, candidates):
        """Save discovered candidates into Neon as inactive models."""

        if not self.database_url:
            raise RuntimeError(
                "DATABASE_URL is not configured"
            )

        saved = []

        with psycopg.connect(self.database_url) as connection:
            with connection.cursor() as cursor:

                for provider in candidates:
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
                            provider.get("api_endpoint"),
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
        """Run discovery, verification screening and database saving."""

        candidates, discovery_errors = self.discover_providers()

        results = [
            self.check_provider(provider)
            for provider in candidates
        ]

        saved = self.save_models(candidates)

        return {
            "agent": "ONI Model Discovery Agent",
            "discovery_sources": [
                "Curated candidates",
                "Hugging Face public model catalogue",
                "GitHub public repository search"
            ],
            "candidates_discovered": len(candidates),
            "models_saved": len(saved),
            "eligible_models": [
                model for model in results
                if model["eligible"]
            ],
            "verification_results": results,
            "discovery_errors": discovery_errors,
            "message": (
                "Public discovery completed. "
                "Unverified providers remain inactive."
            )
        }


model_discovery_agent = ModelDiscoveryAgent()


def discover_video_models():
    return model_discovery_agent.run()

