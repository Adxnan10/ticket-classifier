from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite+aiosqlite:///./tickets.db"
    openrouter_api_key: str | None = None
    llm_model: str = "openrouter/deepseek/deepseek-v4.1-flash"


def get_settings() -> Settings:
    return Settings()
