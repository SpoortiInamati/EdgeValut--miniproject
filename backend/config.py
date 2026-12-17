import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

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

    SECRET_KEY: str = os.getenv("EDGEVAULT_SECRET_KEY", "edgevault-super-secure-industrial-key-2026")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours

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

    # Supabase Integration for Employee Details & Login Details
    SUPABASE_PROJECT_ID: str = os.getenv("SUPABASE_PROJECT_ID", "lpznjxutxinxyzuvdhlu")
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", f"https://{SUPABASE_PROJECT_ID}.supabase.co")
    SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", os.getenv("SUPABASE_KEY", "sb_publishable_vPj6rs0jleEAQSZYj8ke5A_vXbwNp7W"))
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

settings = Settings()
