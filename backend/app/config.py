from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="GCG_")

    database_url: str = "sqlite:///./dev.db"
    cookie_secure: bool = False  # set GCG_COOKIE_SECURE=true behind HTTPS
    session_cookie: str = "gcg_session"
    session_idle_days: int = 7
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    min_password_length: int = 8
    storage_dir: str = "storage"  # kept outside any public folder; served only via ownership-checked routes
    max_upload_bytes: int = 10 * 1024 * 1024

    # Bill reading. The key comes from the environment / backend/.env only, never from code.
    gemini_api_key: str | None = Field(default=None, validation_alias=AliasChoices("GCG_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"))
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: int = 60
    read_min_confidence: float = 0.8  # below this a value is only suggested, never written to the bill
    blur_min_sharpness: float = 60.0  # Laplacian variance at 1000px width; below = "needs retake"
    min_image_side_px: int = 400

    # Gmail API OAuth. Secrets are read only by the backend and never returned to clients.
    gmail_client_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GCG_GOOGLE_CLIENT_ID", "GCG_GMAIL_CLIENT_ID", "GOOGLE_CLIENT_ID", "GMAIL_CLIENT_ID"),
    )
    gmail_client_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GCG_GOOGLE_CLIENT_SECRET", "GCG_GMAIL_CLIENT_SECRET", "GOOGLE_CLIENT_SECRET", "GMAIL_CLIENT_SECRET"),
    )
    gmail_redirect_uri: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GCG_GOOGLE_REDIRECT_URI", "GCG_GMAIL_REDIRECT_URI", "GOOGLE_REDIRECT_URI", "GMAIL_REDIRECT_URI"),
    )
    gmail_token_encryption_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GCG_TOKEN_ENCRYPTION_KEY", "GCG_GMAIL_TOKEN_ENCRYPTION_KEY", "TOKEN_ENCRYPTION_KEY", "GMAIL_TOKEN_ENCRYPTION_KEY"),
    )
    public_base_url: str = Field(
        default="http://localhost:3000",
        validation_alias=AliasChoices("GCG_FRONTEND_URL", "GCG_PUBLIC_BASE_URL", "FRONTEND_URL", "PUBLIC_BASE_URL"),
    )

    @property
    def google_client_id(self) -> str | None:
        return self.gmail_client_id

    @property
    def google_client_secret(self) -> str | None:
        return self.gmail_client_secret

    @property
    def google_redirect_uri(self) -> str | None:
        return self.gmail_redirect_uri

    @property
    def token_encryption_key(self) -> str | None:
        return self.gmail_token_encryption_key

    @property
    def frontend_url(self) -> str:
        return self.public_base_url

    # Matching tolerances (spec section 4) - kept in one place so they can be tuned.
    amount_tolerance_rupees: float = 1.0
    date_window_days: int = 7
    name_similarity_pct: int = 85


settings = Settings()
