"""Application configuration."""

import os
from pathlib import Path


class Config:
    SECRET_KEY = os.environ.get("ASSESSFLOW_SECRET_KEY")
    ENVIRONMENT = os.environ.get("ASSESSFLOW_ENV", "development").lower()
    DATABASE = os.environ.get("ASSESSFLOW_DATABASE") or os.environ.get("DATABASE_URL") or str(Path(__file__).resolve().parent / "instance" / "assessflow.sqlite3")
    DEBUG = os.environ.get("ASSESSFLOW_DEBUG", "false").lower() == "true"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = ENVIRONMENT == "production" or os.environ.get("ASSESSFLOW_SECURE_COOKIES", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8

