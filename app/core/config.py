# Implements TSD Section 7.2: Python 3.11+, pydantic 2+
# Implements TSD Section 9: Environment Variables (required)
# Implements TSD Section 10: Constraints & Limitations (Da Nang BBox)

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field, SecretStr, field_validator
from typing import Any, Dict, List, Literal, Optional
import json

class Settings(BaseSettings):
    # Implements TSD Section 5: Executive Summary
    PROJECT_NAME: str = "Da Nang Construction alert"
    VERSION: str = "0.1.1"
    BRIEF_DESCRIPTION: str = "A lightweight, serverless web application for finding the 5 nearest construction/real-estate points of interest in Da Nang, Vietnam."

    # --- Required Environment Variables (TSD Section 9) ---
    # MAPBOX_TOKEN: str = Field(..., description="Mapbox Geocoding API Token") # Disabled
    MAPBOX_TOKEN: Optional[str] = Field(None, description="Mapbox Geocoding API Token (Disabled)")
    CLOUDFLARE_TURNSTILE_SECRET: Optional[str] = Field(
        None,
        description="Cloudflare Turnstile Secret Key",
        validation_alias=AliasChoices("CLOUDFLARE_TURNSTILE_SECRET", "TURNSTILE_SECRET_KEY"),
    )
    CLOUDFLARE_TURNSTILE_SITE_KEY: Optional[str] = Field(
        None,
        description="Cloudflare Turnstile Site Key (Public)",
        validation_alias=AliasChoices("CLOUDFLARE_TURNSTILE_SITE_KEY", "TURNSTILE_SITE_KEY"),
    )
    REDIS_URL: Optional[str] = Field(None, description="Redis URL for quota/session enforcement")
    UPSTASH_REDIS_REST_URL: Optional[str] = Field(None, description="Upstash Redis REST URL")
    UPSTASH_REDIS_REST_TOKEN: Optional[str] = Field(None, description="Upstash Redis REST Token")
    SMOKE_TURNSTILE_TOKEN: Optional[str] = Field(None, description="Secure bypass token for Turnstile during smoke tests")
    ENV: str = Field(
        "development",
        description="Application environment (e.g., production, development)",
        validation_alias=AliasChoices("ENV", "ENVIRONMENT"),
    )
    VERCEL_ENV: Optional[str] = Field(
        None,
        description="Vercel deployment environment (production, preview, development)",
    )
    SENTRY_DSN: Optional[str] = Field(None, description="Sentry DSN for error reporting")
    SENTRY_FRONTEND_DSN: Optional[str] = Field(None, description="Sentry Frontend DSN for error reporting")
    SENTRY_TRACES_SAMPLE_RATE: Optional[float] = Field(None, description="Sentry trace sample rate")
    POSTHOG_API_KEY: Optional[str] = Field(
        None,
        description="PostHog project API key",
        validation_alias=AliasChoices("POSTHOG_API_KEY", "POSTHOG_PROJECT_API_KEY"),
    )
    POSTHOG_HOST: str = Field("https://us.i.posthog.com", description="PostHog ingestion host")
    RELEASE: Optional[str] = Field(None, description="Application release version for Sentry")
    MAX_MAPBOX_MONTHLY: int = Field(90000, description="Hard cap for Mapbox requests per month (TSD 10)")
    TURNSTILE_PREVIEW_HOSTNAME_SUFFIX: str = Field("-arnonis-projects.vercel.app", description="Suffix for allowed preview Turnstile hostnames")

    # --- Feature Flags (Impl Plan 2.1) ---
    ENABLE_REDIS: bool = Field(False, description="Feature flag for Redis")
    ENABLE_PAID_TIER: bool = Field(True, description="Feature flag for Paid Tier")
    SECRET_KEY: str = Field("dev_insecure_secret", description="Secret key for signing cookies")
    RATE_LIMIT_HMAC_SECRET: Optional[str] = Field(
        None,
        description="Dedicated HMAC secret for opaque rate-limit identities",
    )
    RATE_LIMITING_ENABLED: bool = Field(True, description="Enable centralized abuse limiting")
    SEARCH_RATE_LIMIT_REQUESTS: int = Field(20, ge=1)
    SEARCH_RATE_LIMIT_WINDOW_SECONDS: int = Field(60, ge=1)
    MAGIC_LINK_IP_RATE_LIMIT_REQUESTS: int = Field(10, ge=1)
    MAGIC_LINK_IP_RATE_LIMIT_WINDOW_SECONDS: int = Field(3600, ge=1)
    MAGIC_LINK_EMAIL_RATE_LIMIT_REQUESTS: int = Field(3, ge=1)
    MAGIC_LINK_EMAIL_RATE_LIMIT_WINDOW_SECONDS: int = Field(900, ge=1)
    UNLOCK_INTENT_RATE_LIMIT_REQUESTS: int = Field(5, ge=1)
    UNLOCK_INTENT_RATE_LIMIT_WINDOW_SECONDS: int = Field(60, ge=1)
    TELEMETRY_RATE_LIMIT_REQUESTS: int = Field(60, ge=1)
    TELEMETRY_RATE_LIMIT_WINDOW_SECONDS: int = Field(60, ge=1)
    ADMIN_BYPASS_TOKEN: Optional[str] = Field(None, description="Signed admin token to bypass quotas/fallbacks")
    DATABASE_URL: Optional[str] = Field(None, description="PostgreSQL connection string (e.g., Neon) with sslmode=require")
    SITECLOCK_NOISE_DATABASE_URL: str | None = Field(
        None, description="Read-only SiteClock serving database for construction noise reports",
    )
    SITECLOCK_NOISE_PINNED_SNAPSHOT_ID: Literal["january-1270"] | None = None
    SITECLOCK_NOISE_OWNER_DECISION: SecretStr | None = None
    APP_ORIGIN: Optional[str] = Field(None, description="Allowed origin for CSRF checks, e.g. https://yourdomain.com")
    APP_BASE_URL: Optional[str] = Field(None, description="Canonical application base URL")
    PUBLIC_BASE_URL: Optional[str] = Field(None, description="Public base URL alias")
    NEXT_PUBLIC_SITE_URL: Optional[str] = Field(None, description="Client-visible site URL")
    SITE_URL: Optional[str] = Field(None, description="Legacy canonical site URL")

    # --- Constraints & Limitations (TSD Section 10) ---
    # Backward-compatible legacy key (prefer APP_BOUNDING_BOX).
    DA_NANG_BBOX: List[float] = Field(
        [108.05, 15.85, 108.35, 16.20], # [min_lon, min_lat, max_lon, max_lat]
        description="Bounding box for Da Nang area [lon_min, lat_min, lon_max, lat_max]"
    )
    APP_BOUNDING_BOX: List[float] = Field(
        [108.05, 15.85, 108.35, 16.20],  # [min_lon, min_lat, max_lon, max_lat]
        description="Application bounding box [lon_min, lat_min, lon_max, lat_max]"
    )

    @field_validator("APP_BOUNDING_BOX", mode="before")
    @classmethod
    def _parse_app_bounding_box(cls, value: Any) -> List[float]:
        """
        Accept APP_BOUNDING_BOX from env in multiple formats:
        - JSON array string: "[108.1,16.0,108.3,16.12]"
        - CSV string: "108.1,16.0,108.3,16.12"
        - Python list/tuple
        """
        if value is None:
            return [108.05, 15.85, 108.35, 16.20]

        parsed: Any = value
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return [108.05, 15.85, 108.35, 16.20]
            if raw.startswith("[") and raw.endswith("]"):
                parsed = json.loads(raw)
            else:
                parsed = [part.strip() for part in raw.split(",")]

        if isinstance(parsed, tuple):
            parsed = list(parsed)

        if not isinstance(parsed, list) or len(parsed) != 4:
            raise ValueError("APP_BOUNDING_BOX must contain exactly 4 numeric values: min_lon,min_lat,max_lon,max_lat")

        try:
            bbox = [float(v) for v in parsed]
        except (TypeError, ValueError) as exc:
            raise ValueError("APP_BOUNDING_BOX values must be numeric") from exc

        min_lon, min_lat, max_lon, max_lat = bbox
        if min_lon >= max_lon or min_lat >= max_lat:
            raise ValueError("APP_BOUNDING_BOX min values must be less than max values")

        return bbox
    
    # --- Other Settings ---
    # Rate limit in seconds (1 req/IP/24h = 86400 seconds)
    RATE_LIMIT_SECONDS: int = 86400
    
    # Mapbox Retry Logic (TSD 6)
    MAPBOX_MAX_RETRIES: int = 2
    MAPBOX_INITIAL_BACKOFF: float = 1.0 # seconds
    
    # Timeout for Mapbox Geocoding (TSD 6)
    MAPBOX_TIMEOUT: int = 8 # seconds

    # Search Radius (TSD FR-005 modified)
    SEARCH_RADIUS_KM: float = 0.1 # 100 meters

    # I18n cache controls
    I18N_LRU_MAX: int = Field(8, description="Max cached languages in process memory", ge=1, le=64)
    I18N_WARMUP: bool = Field(True, description="Warm up translation cache at import time")

    # --- MVP102 New Settings ---
    
    # Identity & Session
    SESSION_COOKIE_NAME: str = "dd_session"
    SESSION_TTL_SECONDS: int = 604800  # 7 days
    ANON_COOKIE_NAME: str = "dd_anon"
    
    # Entitlement Cache (unified 10 minutes)
    ENTITLEMENT_CACHE_TTL_SECONDS: int = 600
    ENTITLEMENT_STALE_SECONDS: int = 300  # 5 min age threshold
    
    # Magic Link Security
    MAGICLINK_TOKEN_BYTES: int = 32
    MAGICLINK_EXPIRY_MINUTES: int = 30
    RESEND_API_KEY: Optional[str] = Field(None, description="Resend API Key for magic links")
    RESEND_FROM_EMAIL: str = "DillDrill <hello@onboarding-seg001.dilldrill.com>"
    RESEND_REPLY_TO: str = "dilldrillteam@gmail.com"
    
    # Merchant of Record (MoR) Settings
    LEMON_SQUEEZY_API_KEY: Optional[str] = Field(None, description="Lemon Squeezy API Key")
    PADDLE_API_KEY: Optional[str] = Field(None, description="Paddle API Key")
    DODO_API_KEY: Optional[str] = Field(None, description="Dodo Payments API Key")
    DODO_WEBHOOK_SECRET: Optional[str] = Field(None, description="Dodo webhook HMAC secret")
    
    # Quota (rolling windows, single-digit caps)
    DAILY_QUOTAS_ENABLED: bool = Field(
        False, description="Enforce daily search credits and successful report submission caps"
    )
    QUOTA_FREE_ROLLING60_SOFT: int = 1
    QUOTA_FREE_ROLLING60_HARD: int = 2
    QUOTA_FREE_ROLLING24H_LIMIT: int = 2
    
    QUOTA_PAID_ROLLING60_SOFT: int = 2
    QUOTA_PAID_ROLLING60_HARD: int = 4
    QUOTA_PAID_ROLLING24H_LIMIT: int = 7
    
    # Precompute
    PRECOMPUTE_MIN_DEMAND: int = 5
    PRECOMPUTE_TOP_CELLS_LIMIT: int = 1000
    PRECOMPUTE_CELL_SIZES: List[int] = [55, 100, 200, 400]
    
    # Anomaly Detection
    ABUSE_SPIKE_MEDIUM: float = 3.0
    ABUSE_SPIKE_HIGH: float = 6.0
    ABUSE_REP_THRESHOLD_LOW: int = 4
    ABUSE_VELOCITY_TTL_SECONDS: int = 600
    ABUSE_SWEEP_TTL_SECONDS: int = 1800
    
    # Band thresholds (fractions of cell_size_m)
    BAND_IMMEDIATE_FRAC: float = 0.15
    BAND_NEARBY_FRAC: float = 0.35
    BAND_WITHIN_CELL_FRAC: float = 0.75

    # --- Legal Configuration ---
    LEGAL_EFFECTIVE_DATE: str = Field("17.04.2026", description="Effective and last-updated date shown in legal documents")
    LEGAL_CONTACT_EMAIL: str = Field("dilldrillteam@gmail.com", description="Contact email shown in legal documents")
    LEGAL_MINIMUM_AGE: str = Field("18", description="Minimum age shown in privacy policy")

    @property
    def is_production(self) -> bool:
        """Return True when startup/security behavior must use production safeguards.

        VERCEL_ENV is the authoritative source on Vercel because it is set by
        the platform. ENV/ENVIRONMENT remains a fallback for non-Vercel local
        and CI contexts. If both sources are present and either says
        production, the stricter production interpretation wins.
        """
        vercel_env = (self.VERCEL_ENV or "").strip().lower()
        app_env = (self.ENV or "").strip().lower()

        if vercel_env:
            return vercel_env == "production" or app_env == "production"

        return app_env == "production"

    @property
    def sentry_release(self) -> str:
        return self.RELEASE or self.VERSION
        
    @property
    def LEGAL_CONFIG(self) -> Dict[str, str]:
        return {
            "date": self.LEGAL_EFFECTIVE_DATE,
            "contact_email": self.LEGAL_CONTACT_EMAIL,
            "minimum_age": self.LEGAL_MINIMUM_AGE,
        }

    # Pydantic configuration
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )

settings = Settings()


def get_settings() -> Settings:
    """Build settings from the current environment.

    Tests use this helper after monkeypatching environment variables so each
    assertion receives a fresh Settings instance.
    """
    return Settings()


def is_inside_da_nang_bbox(lat: float, lon: float) -> bool:
    """Implements TSD Section 10: Only Da Nang bounding box accepted."""
    min_lon, min_lat, max_lon, max_lat = settings.DA_NANG_BBOX
    return min_lat <= lat <= max_lat and min_lon <= lon <= max_lon


def is_inside_app_bbox(lat: float, lon: float) -> bool:
    """Checks if coordinates are inside configured APP_BOUNDING_BOX."""
    min_lon, min_lat, max_lon, max_lat = settings.APP_BOUNDING_BOX
    return min_lat <= lat <= max_lat and min_lon <= lon <= max_lon
