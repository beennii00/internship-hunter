from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]  # repo root


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://ih:change-me@127.0.0.1:5433/internship_hunter"
    secret_key: str = ""
    data_dir: Path = ROOT / "data"

    llm_provider: str = "ollama"  # ollama (free, local) | anthropic (paid) | gemini (free tier)
    ollama_url: str = "http://127.0.0.1:11434"
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    gemini_min_interval: float = Field(6.5, ge=0)  # seconds between Gemini calls (free tier ~10/min)
    llm_model: str = ""  # empty = provider default (see model())
    llm_model_bulk: str = ""

    google_client_secrets_file: Path = ROOT / "secrets" / "google_client.json"
    search_provider: str = "none"  # none (free sources only) | searxng (self-hosted, free) | brave | tavily | serper
    search_api_key: str = ""
    google_maps_api_key: str = ""  # optional: Places API (free monthly allowance; app caps usage below it)
    google_maps_monthly_cap: int = Field(900, ge=0, le=1000)
    tavily_monthly_cap: int = Field(950, ge=0, le=100000)  # web searches per month, all uses together
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    infojobs_client_id: str = ""
    infojobs_client_secret: str = ""

    max_emails_per_day: int = Field(15, ge=0, le=100)
    max_emails_per_hour: int = Field(5, ge=0, le=30)

    @field_validator("data_dir", "google_client_secrets_file", mode="after")
    @classmethod
    def _abs(cls, v: Path) -> Path:
        return v if v.is_absolute() else (ROOT / "backend" / v).resolve()

    @field_validator("search_provider")
    @classmethod
    def _provider(cls, v: str) -> str:
        if v not in {"none", "searxng", "brave", "tavily", "serper"}:
            raise ValueError("SEARCH_PROVIDER must be none, searxng, brave, tavily or serper")
        return v

    @field_validator("llm_provider")
    @classmethod
    def _llm(cls, v: str) -> str:
        if v not in {"ollama", "anthropic", "gemini"}:
            raise ValueError("LLM_PROVIDER must be ollama, anthropic or gemini")
        return v

    def model(self) -> str:
        # NOTE: qwen3:4b fits a 4 GB GPU; set LLM_MODEL=qwen3:8b for better writing if speed is acceptable
        return self.llm_model or {"ollama": "qwen3:4b", "anthropic": "claude-opus-5-5",
                                  "gemini": "gemini-3.8-flash"}[self.llm_provider]

    def _valid_fernet(self) -> bool:
        from cryptography.fernet import Fernet
        try:
            Fernet(self.secret_key)  # the .env.example placeholder is not a valid key
            return True
        except (ValueError, TypeError):
            return False

    def integrations(self) -> dict[str, bool]:
        """What is configured. Used by /health and Settings page — never fakes success."""
        from .services import llm  # local import: llm imports config

        return {
            "llm": llm.available(),
            "gmail_client": self.google_client_secrets_file.exists(),
            "web_search": self.search_provider == "tavily" and bool(self.search_api_key),
            "google_maps": bool(self.google_maps_api_key),
            "adzuna": bool(self.adzuna_app_id and self.adzuna_app_key),
            "infojobs": bool(self.infojobs_client_id and self.infojobs_client_secret),
            "token_encryption": self._valid_fernet(),
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
