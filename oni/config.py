
import os


class Settings:
    database_url: str = os.getenv("DATABASE_URL", "")

    oni_api_key: str = os.getenv("ONI_API_KEY", "")

    ollama_api_key: str = os.getenv("OLLAMA_API_KEY", "")

    ollama_chat_completions_url: str = os.getenv(
        "OLLAMA_CHAT_COMPLETIONS_URL",
        "https://ollama.com/v1/chat/completions"
    )

    ollama_model: str = os.getenv(
        "OLLAMA_MODEL",
        "deepseek-v4.1-flash"
    )

    blob_read_write_token: str = os.getenv(
        "BLOB_READ_WRITE_TOKEN",
        ""
    )


settings = Settings()
