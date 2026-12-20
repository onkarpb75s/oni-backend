
import os


class Settings:
    database_url: str = os.getenv("DATABASE_URL", "")

    oni_api_key: str = os.getenv("ONI_API_KEY", "")

    # Groq AI configuration
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")

    groq_chat_completions_url: str = os.getenv(
        "GROQ_CHAT_COMPLETIONS_URL",
        "https://api.groq.com/openai/v1/chat/completions"
    )

    groq_model: str = os.getenv(
        "GROQ_MODEL",
        "openai/gpt-oss-20b"
    )

    # Keep Ollama configuration for fallback
    ollama_api_key: str = os.getenv("OLLAMA_API_KEY", "")

    ollama_chat_completions_url: str = os.getenv(
        "OLLAMA_CHAT_COMPLETIONS_URL",
        "https://ollama.com/v1/chat/completions"
    )

    ollama_model: str = os.getenv(
        "OLLAMA_MODEL",
        "deepseek-v4.1-flash"
    )

    # Vercel Blob storage
    blob_read_write_token: str = os.getenv(
        "BLOB_READ_WRITE_TOKEN",
        ""
    )
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")

    groq_chat_completions_url: str = os.getenv(   
        "GROQ_CHAT_COMPLETIONS_URL",
        "https://api.groq.com/openai/v1/chat/completions"
    )

    groq_model: str = os.getenv(
        "GROQ_MODEL",
        "llama-3.3-70b-versatile"
    )

settings = Settings()
