from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Load .env into os.environ so LiteLLM picks up any provider key (OpenRouter, OpenAI, Anthropic, Gemini).
load_dotenv()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite+aiosqlite:///./tickets.db"
    use_live_llm: bool = False
    llm_model: str = "openrouter/deepseek/deepseek-v4.1-flash"


def get_settings() -> Settings:
    return Settings()
