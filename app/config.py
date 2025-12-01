from pydantic_settings import BaseSettings
from pydantic import AnyHttpUrl
from pathlib import Path


class Settings(BaseSettings):
    api_v1_prefix: str = "/api"
    environment: str = "local"
    base_url: AnyHttpUrl | None = None  # ex: http://localhost:8000
    coordinate_epsg: int = 3021
    storage_dir: Path = Path(__file__).resolve().parent.parent / "storage"
    openai_api_key: str | None = None   # om du vill använda OpenAI/LLM

    class Config:
        env_file = ".env"


settings = Settings()
settings.storage_dir.mkdir(parents=True, exist_ok=True)
