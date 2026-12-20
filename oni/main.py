from fastapi import FastAPI, HTTPException, Header
from oni.config import settings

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
