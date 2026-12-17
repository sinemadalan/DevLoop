from pathlib import Path
from typing import Annotated, Literal

from pydantic import PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    database_url: str = "sqlite:///./data/devloop.db"
    data_dir: Path = Path("./data")
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    preview_origin: str = "http://localhost:8001"
    model_provider: str | None = None
    model_id: str | None = None
    model_api_key: SecretStr | None = None
    model_thinking_level: str | None = None
    run_timeout_sec: PositiveInt = 1800
    provider_timeout_sec: PositiveInt = 600
    sandbox_timeout_sec: PositiveInt = 300
    pipeline_mode: Literal["fake", "fixture", "real"] = "fake"

    @field_validator("data_dir")
    @classmethod
    def resolve_data_dir(cls, value: Path) -> Path:
        return REPO_ROOT / value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_cors_origins(cls, value: str | list[str]) -> list[str]:
        entries = value.split(",") if isinstance(value, str) else value
        origins = [entry.strip() for entry in entries if entry.strip()]
        if "*" in origins:
            raise ValueError("CORS_ORIGINS must contain explicit origins.")
        return origins

    @field_validator("model_provider", "model_id", "model_api_key", "model_thinking_level", mode="before")
    @classmethod
    def normalize_blank_model_setting(cls, value: object) -> object:
        return None if value == "" else value
