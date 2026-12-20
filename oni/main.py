
@app.post("/api/v1/groq/test")
def test_groq(request: OllamaRequest):
    if not settings.groq_api_key:
        raise HTTPException(503, "Groq API key not configured")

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
            detail="Could not complete the Groq request"
        )
