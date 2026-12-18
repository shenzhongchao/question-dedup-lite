"""Application settings loaded from environment variables."""

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SESSION_SECRET = "change-me-session-secret-key-32-chars-min"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    storage_mode: Literal["lite"] = "lite"
    data_dir: str = "./data"

    # Server
    app_env: str = "development"
    log_level: str = "INFO"
    static_dir: str = str(Path(__file__).resolve().parents[2] / "frontend" / "dist")
    upload_dir: str = ""

    # Auth
    admin_password: str = ""
    session_secret: str = DEFAULT_SESSION_SECRET
    api_key_touch_interval_seconds: int = 60

    database_url: str = ""

    # Dedup engine defaults
    norm_version: str = "v1"
    default_representative_limit: int = 10
    max_recall_chars: int = 1500
    max_scoring_chars: int = 1500
    max_diff_chars: int = 1500

    @model_validator(mode="after")
    def _validate_backend_and_secrets(self) -> "Settings":
        if not self.database_url:
            path = (self.resolved_data_dir / "question_dedup.db").as_posix()
            self.database_url = f"sqlite+aiosqlite:///{path}"
        elif not self.database_url.startswith("sqlite+aiosqlite:///"):
            raise ValueError("Lite requires a sqlite+aiosqlite database URL")

        # Auto-generate and persist a local session secret when left as placeholder
        if self.session_secret == DEFAULT_SESSION_SECRET:
            self.session_secret = _load_or_create_session_secret(self.resolved_data_dir)

        return self

    @property
    def resolved_data_dir(self) -> Path:
        return Path(self.data_dir).resolve()

    @property
    def resolved_upload_dir(self) -> Path:
        if self.upload_dir:
            return Path(self.upload_dir).resolve()
        return self.resolved_data_dir / "uploads"


def _load_or_create_session_secret(data_dir: Path) -> str:
    """Persist an auto-generated session secret so zero-config startups stay secure."""
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        secret_file = data_dir / ".session_secret"
        if secret_file.is_file():
            existing = secret_file.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                return existing
        generated = secrets.token_urlsafe(36)
        secret_file.write_text(generated, encoding="utf-8")
        return generated
    except OSError:
        return secrets.token_urlsafe(36)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
