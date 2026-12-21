
import httpx
import psycopg

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from oni.agents.storage import store_magic_hour_video
from oni.config import settings
from oni.workflows.intake import process_video_request
from oni.workflows.video_factory import run_video_factory

from oni.agents.video_generation import (
    check_video_generation_providers,
    discover_video_generation_models,
    ShotstackAdapter
)

from oni.agents.script import create_video_script
from oni.agents.monitoring import (
    record_agent_event,
    monitor_video_job
)
from oni.agents.publishing import prepare_video_for_publishing
from oni.agents.scheduling import (
    schedule_video,
    get_due_schedules
)
from oni.agents.storage import store_generated_video
from oni.agents.model_discovery import discover_video_models
from oni.agents.quota_manager import check_video_quotas

from oni.agents.magic_hour import (
    check_magic_hour_balance,
    estimate_magic_hour_video_cost,
    check_magic_hour_video_status,
    generate_magic_hour_video
)


app = FastAPI(
    title="ONI AI Video Factory",
    description="Central backend for ONI AI agents",
    version="1.1.0"
)


# =====================================
# REQUEST MODELS
# =====================================

class OllamaRequest(BaseModel):
    message: str


class AnalyzeRequest(BaseModel):
    prompt: str
    title: str = ""


class VideoFactoryRequest(BaseModel):
    prompt: str
    title: str = ""
    duration_seconds: int = 30
    style: str = "cinematic"
    target_platform: str = "youtube"


class VideoQuoteScene(BaseModel):
    prompt: str
    duration_seconds: int = 5


class VideoQuoteRequest(BaseModel):
    scenes: list[VideoQuoteScene]
    model: str | None = None


# =====================================
# BASIC HEALTH
# =====================================

@app.get("/")
def home():
    return {
        "system": "ONI",
        "message": "ONI AI Video Factory backend is running"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


# =====================================
# SYSTEM STATUS
# =====================================

@app.get("/api/v1/status")
def system_status():
    return {
        "oni": "online",
        "database_configured": bool(settings.database_url),
        "groq_configured": bool(settings.groq_api_key),
        "ollama_configured": bool(settings.ollama_api_key),
        "blob_configured": bool(settings.blob_read_write_token)
    }


# =====================================
# DATABASE TEST
# =====================================

@app.get("/api/v1/database/test")
def test_database():

    if not settings.database_url:
        raise HTTPException(
            status_code=503,
            detail="Database not configured"
        )

    try:
        with psycopg.connect(
            settings.database_url,
            connect_timeout=5
        ) as connection:

            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                result = cursor.fetchone()

        return {
            "database": "connected",
            "test_query": result[0]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed"
        )


# =====================================
# OLLAMA TEST - OPTIONAL
# =====================================

@app.post("/api/v1/ollama/test")
def test_ollama(request: OllamaRequest):

    if not settings.ollama_api_key:
        raise HTTPException(
            status_code=503,
            detail="Ollama API key not configured"
        )

    payload = {
        "model": settings.ollama_model,
        "messages": [
            {
                "role": "system",
                "content": "You are ONI, the central AI orchestrator."
            },
            {
                "role": "user",
                "content": request.message
            }
        ],
        "stream": False
    }

    try:
        response = httpx.post(
            settings.ollama_chat_completions_url,
            headers={
                "Authorization": f"Bearer {settings.ollama_api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=45
        )

        response.raise_for_status()
        data = response.json()

        return {
            "status": "success",
            "provider": "Ollama",
            "response": data["choices"][0]["message"]["content"]
        }

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Ollama returned HTTP {exc.response.status_code}"
        )

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Ollama request failed"
        )


# =====================================
# GROQ TEST
# =====================================

@app.post("/api/v1/groq/test")
def test_groq(request: OllamaRequest):

    if not settings.groq_api_key:
        raise HTTPException(
            status_code=503,
            detail="Groq API key not configured"
        )

    payload = {
        "model": settings.groq_model,
        "messages": [
            {
                "role": "system",
                "content": "You are ONI, the central AI orchestrator of an AI video factory."
            },
            {
                "role": "user",
                "content": request.message
            }
        ],
        "stream": False
    }

    try:
        response = httpx.post(
            settings.groq_chat_completions_url,
            headers={
                "Authorization": f"Bearer {settings.groq_api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=45
        )

        response.raise_for_status()
        data = response.json()

        return {
            "status": "success",
            "provider": "Groq",
            "model": settings.groq_model,
            "response": data["choices"][0]["message"]["content"]
        }

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Groq returned HTTP {exc.response.status_code}"
        )

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Groq request failed"
        )


# =====================================
# LANGGRAPH VIDEO REQUEST ANALYSIS
# =====================================

@app.post("/api/v1/video-jobs/analyze")
def analyze_video_job(request: AnalyzeRequest):

    try:
        result = process_video_request(
            prompt=request.prompt,
            title=request.title
        )

        return {
            "system": "ONI",
            "workflow": "LangGraph",
            "result": result
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Video request analysis failed"
        )


# =====================================
# CREATE VIDEO JOB IN NEON
# =====================================

@app.post("/api/v1/video-jobs")
@app.post("/v1/video-jobs")
def create_video_job(request: AnalyzeRequest):

    if not settings.database_url:
        raise HTTPException(
            status_code=503,
            detail="Database not configured"
        )

    try:
        with psycopg.connect(
            settings.database_url,
            connect_timeout=5
        ) as connection:

            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO video_jobs (
                        prompt,
                        title,
                        status
                    )
                    VALUES (%s, %s, %s)
                    RETURNING id, prompt, title, status, created_at
                    """,
                    (
                        request.prompt,
                        request.title,
                        "pending"
                    )
                )

                job = cursor.fetchone()

        return {
            "system": "ONI",
            "message": "Video job created successfully",
            "job": {
                "id": str(job[0]),
                "prompt": job[1],
                "title": job[2],
                "status": job[3],
                "created_at": job[4].isoformat()
            }
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not create video job"
        )


# =====================================
# RETRIEVE VIDEO JOB
# =====================================

@app.get("/api/v1/video-jobs/{job_id}")
def get_video_job(job_id: str):

    if not settings.database_url:
        raise HTTPException(
            status_code=503,
            detail="Database not configured"
        )

    try:
        with psycopg.connect(
            settings.database_url,
            connect_timeout=5
        ) as connection:

            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, prompt, title, status,
                           selected_model, error_message,
                           created_at, updated_at
                    FROM video_jobs
                    WHERE id = %s
                    """,
                    (job_id,)
                )

                job = cursor.fetchone()

        if not job:
            raise HTTPException(
                status_code=404,
                detail="Video job not found"
            )

        return {
            "id": str(job[0]),
            "prompt": job[1],
            "title": job[2],
            "status": job[3],
            "selected_model": job[4],
            "error_message": job[5],
            "created_at": job[6].isoformat() if job[6] else None,
            "updated_at": job[7].isoformat() if job[7] else None
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not retrieve video job"
        )


# =====================================
# MODEL DISCOVERY AGENT
# =====================================

@app.post("/api/v1/models/discover")
def discover_models():

    try:
        result = discover_video_models()

        return {
            "system": "ONI",
            "agent": "Model Discovery Agent",
            "result": result
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Model discovery failed"
        )


# =====================================
# QUOTA MANAGER AGENT
# =====================================

@app.post("/api/v1/models/check-quotas")
def check_model_quotas():

    try:
        result = check_video_quotas()

        return {
            "system": "ONI",
            "agent": "Quota Manager Agent",
            "result": result
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Quota verification failed"
        )


# =====================================
# VIDEO STORAGE
# =====================================

@app.post("/api/v1/videos/store")
def store_video_endpoint(
    file_path: str,
    job_id: str,
    duration_seconds: float = None,
    resolution: str = None
):

    try:
        result = store_generated_video(
            file_path=file_path,
            job_id=job_id,
            duration_seconds=duration_seconds,
            resolution=resolution
        )

        return {
            "system": "ONI",
            "result": result
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Video storage failed"
        )


# =====================================
# SCHEDULING AGENT
# =====================================

@app.post("/api/v1/schedules")
def create_video_schedule(
    video_id: str,
    platform: str,
    scheduled_at: str,
    timezone_name: str = "Europe/Berlin"
):

    try:
        return schedule_video(
            video_id=video_id,
            platform=platform,
            scheduled_at=scheduled_at,
            timezone_name=timezone_name
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Schedule creation failed"
        )


@app.get("/api/v1/schedules/due")
def list_due_schedules(limit: int = 20):

    try:
        return {
            "system": "ONI",
            "agent": "Scheduling Agent",
            "schedules": get_due_schedules(limit)
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not retrieve due schedules"
        )


# =====================================
# PUBLISHING AGENT
# =====================================

@app.post("/api/v1/publishing/prepare/{schedule_id}")
def prepare_publishing_endpoint(schedule_id: str):

    try:
        return prepare_video_for_publishing(schedule_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Publishing preparation failed"
        )


# =====================================
# MONITORING AGENT
# =====================================

@app.post("/api/v1/monitoring/log")
def create_monitoring_log(
    agent_name: str,
    action: str,
    status: str,
    job_id: str = None
):

    try:
        return record_agent_event(
            agent_name=agent_name,
            action=action,
            status=status,
            job_id=job_id
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Monitoring log creation failed"
        )


@app.get("/api/v1/monitoring/jobs/{job_id}")
def get_monitoring_status(job_id: str):

    try:
        return monitor_video_job(job_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Monitoring request failed"
        )


# =====================================
# SCRIPT GENERATION
# =====================================

@app.post("/api/v1/scripts/generate")
def generate_script_endpoint(
    prompt: str,
    duration_seconds: int = 30,
    style: str = "cinematic",
    target_platform: str = "youtube"
):

    try:
        return create_video_script(
            prompt=prompt,
            duration_seconds=duration_seconds,
            style=style,
            target_platform=target_platform
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Script generation failed"
        )


# =====================================
# ONI VIDEO FACTORY
# =====================================

@app.post("/api/v1/video-factory/run")
def run_oni_video_factory(request: VideoFactoryRequest):

    try:
        if not 5 <= request.duration_seconds <= 180:
            raise HTTPException(
                status_code=400,
                detail="Duration must be between 5 and 180 seconds"
            )

        result = run_video_factory(
            prompt=request.prompt,
            title=request.title,
            duration_seconds=request.duration_seconds,
            style=request.style,
            target_platform=request.target_platform
        )

        return {
            "system": "ONI",
            "message": "Video factory workflow executed",
            "result": result
        }

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="ONI video factory execution failed"
        )


# =====================================
# SHOTSTACK MODEL DISCOVERY
# =====================================

@app.get("/api/v1/video-generation/models")
def discover_video_models_endpoint():

    try:
        return discover_video_generation_models()

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Shotstack model discovery failed: {str(exc)[:200]}"
        )


# =====================================
# SHOTSTACK VIDEO QUOTE
# =====================================

@app.post("/api/v1/video-generation/quote")
def video_generation_quote_endpoint(request: VideoQuoteRequest):

    try:
        if not request.scenes:
            raise HTTPException(
                status_code=400,
                detail="At least one scene is required."
            )

        if len(request.scenes) > 20:
            raise HTTPException(
                status_code=400,
                detail="Maximum 20 scenes per quote."
            )

        adapter = ShotstackAdapter()
        model_id = adapter.select_video_model(request.model)

        scene_quotes = []
        total_credits = 0.0
        total_duration = 0

        for index, scene in enumerate(request.scenes):

            if not scene.prompt.strip():
                raise HTTPException(
                    status_code=400,
                    detail=f"Scene {index + 1} has an empty prompt."
                )

            duration = scene.duration_seconds

            if not 1 <= duration <= 30:
                raise HTTPException(
                    status_code=400,
                    detail=f"Scene {index + 1} duration must be between 1 and 30 seconds."
                )

            quote = adapter.estimate_cost(
                prompt=scene.prompt,
                model=model_id,
                duration_seconds=duration
            )

            credits = float(quote["estimated_credits"])

            total_credits += credits
            total_duration += duration

            scene_quotes.append({
                "scene": index + 1,
                "duration_seconds": duration,
                "estimated_credits": credits,
                "ceiling": quote.get("ceiling")
            })

        return {
            "status": "quote_ready",
            "provider": "Shotstack",
            "model": model_id,
            "scene_count": len(scene_quotes),
            "total_duration_seconds": total_duration,
            "estimated_total_credits": round(total_credits, 4),
            "scenes": scene_quotes,
            "generation_started": False,
            "approval_required": True
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Video quote failed: {str(exc)[:500]}"
        )


# =====================================
# VIDEO GENERATION PROVIDERS
# =====================================

@app.get("/api/v1/video-generation/providers")
def video_generation_providers_endpoint():

    try:
        return check_video_generation_providers()

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc)
        )


# =====================================
# SHOTSTACK VIDEO GENERATION
# =====================================

@app.post("/api/v1/video-generation/generate")
def video_generation_endpoint(payload: dict):

    try:
        scenes = payload.get("scenes", [])
        model = payload.get("model")
        resolution = payload.get("resolution", "hd")

        if payload.get("confirm_generation") is not True:
            raise HTTPException(
                status_code=400,
                detail="Explicit generation approval is required."
            )

        if not scenes:
            raise HTTPException(
                status_code=400,
                detail="At least one scene is required."
            )

        adapter = ShotstackAdapter()

        result = adapter.submit_generation(
            scenes=scenes,
            model=model,
            resolution=resolution
        )

        return {
            "system": "ONI",
            "status": "success",
            "generation": result
        }

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Video generation failed: {str(exc)[:300]}"
        )


# =====================================
# MAGIC HOUR - ACCOUNT BALANCE
# =====================================

@app.get("/api/v1/magic-hour/balance")
def magic_hour_balance_endpoint():

    try:
        return check_magic_hour_balance()

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Magic Hour returned HTTP {exc.response.status_code}"
        )

    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Magic Hour balance check failed"
        )


# =====================================
# MAGIC HOUR - COST ESTIMATE
# =====================================

@app.post("/api/v1/magic-hour/estimate")
def magic_hour_estimate_endpoint(payload: dict):

    try:
        prompt = payload.get("prompt", "")
        duration = payload.get("duration_seconds", 5)
        model = payload.get("model", "ltx-2.5")
        resolution = payload.get("resolution", "480p")
        audio = payload.get("audio", False)

        if not isinstance(prompt, str) or not prompt.strip():
            raise HTTPException(
                status_code=400,
                detail="A valid prompt is required."
            )

        if not isinstance(duration, int) or not 1 <= duration <= 60:
            raise HTTPException(
                status_code=400,
                detail="Duration must be between 1 and 60 seconds."
            )

        return estimate_magic_hour_video_cost(
            prompt=prompt,
            duration_seconds=duration,
            model=model,
            resolution=resolution,
            audio=audio
        )

    except HTTPException:
        raise

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Magic Hour returned HTTP {exc.response.status_code}"
        )

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Magic Hour cost estimate failed"
        )


# =====================================
# MAGIC HOUR - GENERATION STATUS
# =====================================

@app.get("/api/v1/magic-hour/status/{project_id}")
def magic_hour_status_endpoint(project_id: str):

    try:
        return check_magic_hour_video_status(project_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Magic Hour returned HTTP {exc.response.status_code}"
        )

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Magic Hour status check failed"
        )
# =====================================
# MAGIC HOUR - VIDEO GENERATION
# =====================================

@app.post("/api/v1/magic-hour/generate")
def magic_hour_generate_endpoint(payload: dict):

    try:
        prompt = payload.get("prompt", "")
        duration = payload.get("duration_seconds", 5)
        model = payload.get("model", "ltx-2.5")
        resolution = payload.get("resolution", "480p")
        audio = payload.get("audio", False)
        confirm = payload.get("confirm_generation", False)

        if not isinstance(prompt, str) or not prompt.strip():
            raise HTTPException(
                status_code=400,
                detail="A valid prompt is required."
            )

        if not isinstance(duration, int) or not 1 <= duration <= 60:
            raise HTTPException(
                status_code=400,
                detail="Duration must be between 1 and 60 seconds."
            )

        result = generate_magic_hour_video(
            prompt=prompt,
            duration_seconds=duration,
            model=model,
            resolution=resolution,
            audio=audio,
            confirm_generation=confirm
        )

        return {
            "system": "ONI",
            "agent": "Video Generation Agent",
            "result": result
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Magic Hour generation failed: {str(exc)[:300]}"
        )

# =====================================
# MAGIC HOUR - STORE GENERATED VIDEO
# =====================================

@app.post("/api/v1/videos/store-magic-hour")
def store_magic_hour_video_endpoint(payload: dict):

    try:
        video_url = payload.get("video_url")

        if not video_url:
            raise HTTPException(
                status_code=400,
                detail="Magic Hour video URL is required."
            )

        duration = payload.get("duration_seconds", 5)
        resolution = payload.get("resolution", "854x480")

        result = store_magic_hour_video(
            video_url=video_url,
            job_id=None,
            duration_seconds=duration,
            resolution=resolution
        )

        return {
            "system": "ONI",
            "agent": "Storage Agent",
            "result": result
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Video storage failed: {str(exc)[:300]}"
        )
