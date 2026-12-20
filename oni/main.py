
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from oni.config import settings
from oni.workflows.intake import process_video_request

import psycopg
import httpx


app = FastAPI(
    title="ONI AI Video Factory",
    description="Central backend for ONI AI agents",
    version="1.0.0"
)


class OllamaRequest(BaseModel):
    message: str


class AnalyzeRequest(BaseModel):
    prompt: str
    title: str = ""


@app.get("/")
def home():
    return {
        "system": "ONI",
        "message": "ONI AI Video Factory backend is running"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/api/v1/status")
def system_status():
    return {
        "oni": "online",
        "database_configured": bool(settings.database_url),
        "groq_configured": bool(settings.groq_api_key),
        "ollama_configured": bool(settings.ollama_api_key),
        "blob_configured": bool(settings.blob_read_write_token)
    }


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

    except httpx.RequestError:
        raise HTTPException(
            status_code=502,
            detail="Could not connect to Ollama"
        )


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

    except httpx.RequestError:
        raise HTTPException(
            status_code=502,
            detail="Could not connect to Groq"
        )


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
