"""Configuration for the AI Used-Car Orchestrator backend."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _parse_cors_origins() -> tuple[str, ...]:
    raw = os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:3100,http://localhost:3100,http://127.0.0.1:5000,http://localhost:5000,http://127.0.0.1:5050,http://localhost:5050,https://your-domain.example.com",
    )
    return tuple(x.strip() for x in raw.split(",") if x.strip())


@dataclass(frozen=True)
class Settings:
    """Runtime settings configurable via environment variables."""

    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL",
            "postgresql://carvault:carvault@127.0.0.1:5432/carvault",
        ).strip()
    )
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "").strip().lower())
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    anthropic_base_url: str = field(default_factory=lambda: os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
    anthropic_model: str = field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"))
    gateway_base_url: str = field(default_factory=lambda: os.getenv("GEMINI_GATEWAY_URL", "http://127.0.0.1:17000/v1"))
    gateway_api_key: str = field(
        default_factory=lambda: os.getenv("GEMINI_API_KEY", os.getenv("OPENAI_API_KEY", "gateway-local"))
    )
    intent_model: str = field(default_factory=lambda: os.getenv("GEMINI_INTENT_MODEL", "gemini-2.5-flash"))
    advisor_model: str = field(default_factory=lambda: os.getenv("GEMINI_ADVISOR_MODEL", "gemini-2.5-flash"))
    deep_model: str = field(default_factory=lambda: os.getenv("GEMINI_DEEP_MODEL", "gemini-4-argon"))
    request_timeout_s: float = field(default_factory=lambda: float(os.getenv("GEMINI_TIMEOUT_S", "60")))
    client_id: str = field(default_factory=lambda: os.getenv("GEMINI_CLIENT_ID", "used-car-concierge"))
    cors_origins: tuple[str, ...] = field(default_factory=_parse_cors_origins)
    internal_api_secret: str = field(default_factory=lambda: os.getenv("INTERNAL_API_SECRET", "").strip())

    @property
    def active_provider(self) -> str:
        if self.llm_provider in ("anthropic", "gateway"):
            return self.llm_provider
        return "anthropic" if self.anthropic_api_key else "gateway"


def get_settings() -> Settings:
    return Settings()
