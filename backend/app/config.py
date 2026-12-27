"""
Configuration loader for the backend.

Reads environment variables from the root `.env` file so API keys
and settings stay out of source code.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# --- Section 1: Locate and load the root .env file ---
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")


class Settings:
    """Holds all runtime configuration values from environment variables."""

    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    TMS_BASE_URL: str = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
    TMS_API_KEY: str = os.getenv("TMS_API_KEY", "")
    ENABLE_EVAL_HOOKS: bool = os.getenv("ENABLE_EVAL_HOOKS", "true").lower() == "true"
    DB_PATH: str = os.getenv("DB_PATH", str(ROOT_DIR / "backend" / "ndr_rescue.db"))


settings = Settings()
