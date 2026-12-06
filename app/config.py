from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "RPH-Sovereign"
    app_version: str = "1.0.0"

    # Local Edge LLM (Ollama)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_embed_model: str = "bge-m3"
    ollama_timeout_seconds: float = 45.0

    # Local Speech-to-Text
    whisper_model: str = "small"
    whisper_compute_type: str = "int8"

    # Storage
    data_dir: Path = Path("./data")
    sqlite_db_path: Path = Path("./data/rph_sovereign.db")

    # ILMU Sovereign Cloud (YTL AI Labs)
    ilmu_api_base: str = "https://api.ytlailabs.tech/v1"
    ilmu_api_key: str = ""
    ilmu_model: str = "ilmu-nemo-super"
    ilmu_timeout_seconds: float = 30.0
    ilmu_allow_demo_simulation: bool = True

    # Hermes Telegram Bot
    telegram_bot_token: str = ""
    telegram_allowed_user_ids: str = ""


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.sqlite_db_path.parent.mkdir(parents=True, exist_ok=True)
