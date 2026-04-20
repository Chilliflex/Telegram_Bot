# app/config.py
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import Optional


class Settings(BaseSettings):
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "meta-llama/llama-4-scout-17b-16e-instruct"

    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: Optional[str] = None

    RAPIDAPI_KEY: str = ""
    YAHOO_FINANCE_HOST: str = "yahoo-finance166.p.rapidapi.com"
    SERP_SEARCH_HOST: str = "real-time-web-search.p.rapidapi.com"

    HF_TOKEN: str = ""
    HF_EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"

    TAVILY_API_KEY: str = ""

    DATABASE_URL: str = "sqlite:///./data/bot.db"
    DEBUG: bool = True

    PRICE_CHECK_INTERVAL_MINUTES: int = 60
    WEEKLY_REPORT_DAY: str = "monday"
    WEEKLY_REPORT_HOUR: int = 9

    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
