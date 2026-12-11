from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
DATA_DIR = BASE_DIR / "data"


def load_settings() -> dict[str, Any]:
    load_dotenv(BASE_DIR / ".env")

    with open(CONFIG_DIR / "profile.yaml", "r", encoding="utf-8") as f:
        profile = yaml.safe_load(f)

    with open(CONFIG_DIR / "companies.yaml", "r", encoding="utf-8") as f:
        companies = yaml.safe_load(f)

    return {
        "profile": profile,
        "companies": companies,
        "env": {
            "smtp_host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
            "smtp_port": int(os.getenv("SMTP_PORT", "587")),
            "smtp_user": os.getenv("SMTP_USER", "").strip(),
            "smtp_pass": os.getenv("SMTP_PASS", "").strip(),
            "recipient_email": os.getenv("RECIPIENT_EMAIL", profile["candidate"]["email"]).strip(),
            "resend_api_key": os.getenv("RESEND_API_KEY", "").strip(),
            "adzuna_app_id": os.getenv("ADZUNA_APP_ID", "").strip(),
            "adzuna_app_key": os.getenv("ADZUNA_APP_KEY", "").strip(),
            "jooble_api_key": os.getenv("JOOBLE_API_KEY", "").strip(),
            "rapidapi_key": os.getenv("RAPIDAPI_KEY", "").strip(),
            "serper_api_key": os.getenv("SERPER_API_KEY", "").strip(),
            "gemini_api_key": os.getenv("GEMINI_API_KEY", "").strip(),
            "groq_api_key": os.getenv("GROQ_API_KEY", "").strip(),
            "min_scrape_minutes": float(os.getenv("MIN_SCRAPE_MINUTES", "32")),
            "max_scrape_minutes": float(os.getenv("MAX_SCRAPE_MINUTES", "42")),
            "dry_run": os.getenv("DRY_RUN", "false").lower() in ("1", "true", "yes"),
        },
    }
