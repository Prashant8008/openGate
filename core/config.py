"""Environment settings loader.

All configuration comes from environment variables (or a local ``.env`` file in
development). Cloud Run injects ``PORT``; everything else is set on the service.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Supabase (service-role key: bypasses RLS, server-side only).
    supabase_url: str = ""
    supabase_service_key: str = ""

    # Redis is optional: used as a short-lived cache for API key lookups.
    redis_url: str = ""

    # Fernet key used to decrypt rows in oauth_connections.encrypted_token.
    encryption_key: str = ""

    # Google Gemini, used by AI-powered skills (invoice extraction, lead research).
    # Use a paid-tier key in production: free-tier prompts may be used by Google.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # Tried once if the main model stays busy (503/429). Empty disables it.
    gemini_fallback_model: str = "gemini-3.1-flash-lite"

    # Google OAuth client (Google Cloud Console -> Credentials -> OAuth client ID, Web app).
    # Its authorized redirect URI must be <PUBLIC_BASE_URL>/oauth/google/callback.
    google_client_id: str = ""
    google_client_secret: str = ""
    # Public URL of this gateway, and of the dashboard (where OAuth returns the user).
    # GitHub OAuth app (github.com -> Settings -> Developer settings -> OAuth Apps).
    # Its callback URL must be <PUBLIC_BASE_URL>/oauth/github/callback. Used by the
    # community skill hub so creators can publish skills from their repos.
    github_client_id: str = ""
    github_client_secret: str = ""
    # Community skills are remote MCP servers. Only public https endpoints are
    # allowed; set this to true on a dev machine to test with http://localhost.
    hub_allow_private_endpoints: bool = False

    # openGate's own Razorpay account, used to sell credit packs (Billing page).
    # Test keys (rzp_test_...) take test payments only. The webhook secret is the
    # one typed when adding <PUBLIC_BASE_URL>/billing/razorpay/webhook in Razorpay.
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""

    # OpenStreetMap place search for the maps and weather skills. The public
    # instance allows ~1 request/second (core/geo.py enforces it); self-host for more.
    nominatim_url: str = "https://nominatim.openstreetmap.org"

    public_base_url: str = "http://localhost:8080"
    dashboard_url: str = "http://localhost:3000"

    port: int = 8080
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Where skills live. Each sub-folder with skill.yaml + handler.py is loaded.
    skills_dir: Path = BASE_DIR / "skills"

    # Seconds an API key lookup stays cached in Redis. 0 disables the cache.
    auth_cache_ttl_seconds: int = Field(default=15, ge=0, le=300)

    # Host headers accepted on /mcp (DNS rebinding protection). Empty means
    # "accept any host", which is what Cloud Run behind API-key auth needs.
    # Example: "mcp.example.com,*.run.app"
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Browser origins allowed to call /skills (the dashboard). "*" allows all.
    cors_allow_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["*"])

    @field_validator("mcp_allowed_hosts", "cors_allow_origins", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
