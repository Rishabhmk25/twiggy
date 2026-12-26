from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite:///./twiggy.db"
    dataset_dir: str = "./twiggy_genie_v1"
    eval_token_rate_limit: int = 120
    eval_token_window_seconds: int = 60
    chat_rate_limit_per_minute: int = 6
    llm_max_turn_seconds: float = 90.0
    trust_proxy_headers: bool = False
    trusted_proxy_cidrs: str = ""
    cors_origins: str = ""
    public_base_url: str = ""
    oauth_enabled: bool = False
    oauth_rate_limit_per_minute: int = 30
    oauth_login_rate_limit_per_minute: int = 10
    delivery_speed_kmph: float = 25.0
    base_dispatch_minutes: int = 5
    fixed_clock_iso: str | None = None
    auto_seed_on_startup: bool = True
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"

    @property
    def normalized_database_url(self) -> str:
        """Normalize postgres URLs to use psycopg v3 driver."""
        url = self.database_url
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def normalized_public_base_url(self) -> str:
        """Return configured PUBLIC_BASE_URL without trailing slashes."""
        return (self.public_base_url or "").strip().rstrip("/")


settings = Settings()
