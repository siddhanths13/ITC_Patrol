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

    # Matching tolerances (spec section 4) - kept in one place so they can be tuned.
    amount_tolerance_rupees: float = 1.0
    date_window_days: int = 7
    name_similarity_pct: int = 85


settings = Settings()
