
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from oni.config import settings
import psycopg
import httpx

app = FastAPI(
    title="ONI AI Video Factory",
    description="Central backend for ONI AI agents",
    version="1.0.0"
)


class OllamaRequest(BaseModel):
    message: str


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
        "ollama_configured": bool(settings.ollama_api_key),
        "blob_configured": bool(settings.blob_read_write_token)
    }


@app.get("/api/v1/database/test")
def test_database():
    if not settings.database_url:
        raise HTTPException(503, "Database not configured")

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
        raise HTTPException(503, "Database connection failed")


@app.post("/api/v1/ollama/test")
def test_ollama(request: OllamaRequest):
    if not settings.ollama_api_key:
        raise HTTPException(503, "Ollama API key not configured")

    payload = {
        "model": settings.ollama_model,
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
            "model": settings.ollama_model,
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
            detail="Could not complete the Ollama request"
        )
