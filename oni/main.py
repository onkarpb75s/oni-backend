
from fastapi import FastAPI, HTTPException
from oni.config import settings
import psycopg

app = FastAPI(
    title="ONI AI Video Factory",
    description="Central backend for ONI AI agents",
    version="1.0.0"
)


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
        raise HTTPException(
            status_code=503,
            detail="DATABASE_URL is not configured"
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
            detail="Database connection failed. Check DATABASE_URL and Neon connectivity."
        )
