# config/settings.py

from pathlib import Path
import re
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parent.parent


LOCAL_ORIGINS = (
    "http://localhost:5173",
    "http://www.localhost:5173",
    "http://127.0.0.1:5173",
    "http://192.168.1.132:5173",
)
LOCAL_ENVIRONMENTS = {"local", "dev", "development"}
DEPLOYED_ENVIRONMENTS = {"production", "prod", "staging"}
ENVIRONMENTS = LOCAL_ENVIRONMENTS | DEPLOYED_ENVIRONMENTS | {"test", "testing"}


def normalize_frontend_origin(value: str, *, deployed: bool) -> str:
    """An exact browser origin, never a wildcard or user-controlled redirect."""
    value = value.strip()
    try:
        parts = urlsplit(value)
        hostname = parts.hostname
        port = parts.port
        if (
            not value
            or not re.match(r"^https?://", value, re.IGNORECASE)
            or re.search(r"[\s\\]", value)
            or parts.scheme not in ("http", "https")
            or not hostname
            or "@" in parts.netloc
            or parts.path not in ("", "/")
            or "?" in value or "#" in value
            or "*" in value
            or port == 0
        ):
            raise ValueError()
        if deployed:
            # Require a DNS hostname for deployed TLS, not a local or raw IP address.
            labels = hostname.split(".")
            if (
                parts.scheme != "https"
                or len(hostname) > 253
                or len(labels) < 2
                or not re.fullmatch(r"(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})", labels[-1])
                or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                       for label in labels)
                or labels[-1] in {"localhost", "local", "internal", "test", "invalid", "example"}
            ):
                raise ValueError()
        host = f"[{hostname}]" if ":" in hostname else hostname
        default_port = 443 if parts.scheme == "https" else 80
        suffix = f":{port}" if port is not None and port != default_port else ""
        return f"{parts.scheme}://{host}{suffix}"
    except (ValueError, UnicodeError):
        raise ValueError(
            "Expected an exact HTTPS DNS origin for deployment"
            if deployed else "Expected an exact HTTP(S) frontend origin"
        ) from None


class Settings(BaseSettings):
    # Environment
    ENV: str = Field(default="local")
    FRONTEND_ORIGIN: str = ""
    CORS_ALLOWED_ORIGINS: str = ""
    ENABLE_DEBUG_ROUTES: bool = False

    @field_validator("ENV")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ENVIRONMENTS:
            raise ValueError("Unknown deployment environment")
        return value

    @property
    def is_deployed(self) -> bool:
        return self.ENV in DEPLOYED_ENVIRONMENTS

    @property
    def frontend_origin(self) -> str:
        return normalize_frontend_origin(
            self.FRONTEND_ORIGIN or (
                "" if self.is_deployed else LOCAL_ORIGINS[1]
            ),
            deployed=self.is_deployed,
        )

    @property
    def cors_origins(self) -> list[str]:
        configured = self.CORS_ALLOWED_ORIGINS.split(",")
        origins = [self.frontend_origin]
        if not self.is_deployed:
            origins.extend(LOCAL_ORIGINS)
        origins.extend(
            normalize_frontend_origin(value, deployed=self.is_deployed)
            for value in configured if value.strip()
        )
        return list(dict.fromkeys(origins))

    @property
    def debug_routes_enabled(self) -> bool:
        return self.ENV in LOCAL_ENVIRONMENTS and self.ENABLE_DEBUG_ROUTES

    @model_validator(mode="after")
    def validate_release_settings(self):
        # Validate both values at startup, before the app serves any requests.
        _ = self.cors_origins
        if self.ENABLE_DEBUG_ROUTES and self.ENV not in LOCAL_ENVIRONMENTS:
            raise ValueError("Debug routes may only be enabled for local development")
        return self

    # Supabase
    SUPABASE_URL: str
    SUPABASE_SECRET_KEY: str = Field(repr=False)
    SUPABASE_PUBLISHABLE_KEY: str = Field(repr=False)

    # Independent WeaveMo feedback signing secret; never derive it from Supabase.
    ANALYSIS_FEEDBACK_SECRET: str = Field(min_length=43, repr=False)

    # Retained non-secret settings for existing environment compatibility.
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60

    # Web Push
    VAPID_PRIVATE_KEY: str = ""
    VAPID_PUBLIC_KEY: str = ""
    VAPID_SUBJECT: str = ""

    @field_validator("SUPABASE_SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, value: str) -> str:
        if not value.startswith("sb_secret_") or len(value) <= len("sb_secret_"):
            raise ValueError("A new Supabase secret API key is required")
        return value

    @field_validator("SUPABASE_PUBLISHABLE_KEY")
    @classmethod
    def validate_publishable_key(cls, value: str) -> str:
        if not value.startswith("sb_publishable_") or len(value) <= len("sb_publishable_"):
            raise ValueError("A new Supabase publishable API key is required")
        return value

    @field_validator("ANALYSIS_FEEDBACK_SECRET")
    @classmethod
    def validate_feedback_secret(cls, value: str) -> str:
        if value.startswith(("sb_secret_", "sb_publishable_")):
            raise ValueError("Feedback signing key must be independent")
        return value

    model_config = SettingsConfigDict(
        env_file=(
            BACKEND_DIR / ".env",
            BACKEND_DIR / ".env.webpush",
        ),
        env_file_encoding="utf-8",
        extra="forbid",
        hide_input_in_errors=True,
    )


settings = Settings()
