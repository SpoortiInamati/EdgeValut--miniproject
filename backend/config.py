import logging
import os
import secrets
from pathlib import Path
from typing import List

BASE_DIR = Path(__file__).resolve().parent.parent
logger = logging.getLogger("edgevault.config")


def _load_secret_key() -> str:
    env_key = os.getenv("EDGEVAULT_SECRET_KEY", "").strip()
    if env_key:
        return env_key
    logger.warning("EDGEVAULT_SECRET_KEY is not set; using an ephemeral secret for this process.")
    return secrets.token_urlsafe(32)


def _load_allowed_origins() -> List[str]:
    raw = os.getenv("EDGEVAULT_ALLOWED_ORIGINS", "http://localhost:5000,http://127.0.0.1:5000")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


class Settings:
    PROJECT_NAME: str = "EdgeVault Predictive Maintenance & Machine Monitoring"
    VERSION: str = "2.4.0"
    API_V1_STR: str = "/api"

    BASE_DIR: Path = BASE_DIR
    DB_PATH: Path = BASE_DIR / "edgevault.db"
    WAL_PATH: Path = BASE_DIR / "edgevault.wal"
    EXPORT_DIR: Path = BASE_DIR / "database_exports"
    SNAPSHOT_DIR: Path = BASE_DIR / "snapshots"
    DATABASE_URL: str = f"sqlite:///{DB_PATH}"

    SECRET_KEY: str = _load_secret_key()
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24
    ALLOWED_ORIGINS: List[str] = _load_allowed_origins()

    DATASET_PATH: Path = BASE_DIR / "details" / "Large_Industrial_Pump_Maintenance_Dataset.csv"
    MODELS_DIR: Path = BASE_DIR / "backend" / "models_ml"
    RF_MODEL_PATH: Path = MODELS_DIR / "rf_model.joblib"
    IF_MODEL_PATH: Path = MODELS_DIR / "if_model.joblib"
    SCALER_PATH: Path = MODELS_DIR / "scaler.joblib"
    METRICS_PATH: Path = MODELS_DIR / "ml_metrics.json"

    CACHE_CAPACITY_MB: int = 1024
    CACHE_MAX_ENTRIES: int = 150
    CACHE_DEFAULT_TTL_MINUTES: int = 60
    MAX_CHECKPOINT_FAILURES: int = 3

    # Optional Supabase sync (disabled unless credentials are configured via environment)
    SUPABASE_PROJECT_ID: str = os.getenv("SUPABASE_PROJECT_ID", "").strip()
    SUPABASE_URL: str = os.getenv(
        "SUPABASE_URL",
        f"https://{SUPABASE_PROJECT_ID}.supabase.co" if SUPABASE_PROJECT_ID else "",
    ).strip()
    SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", os.getenv("SUPABASE_KEY", "")).strip()
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()


settings = Settings()
