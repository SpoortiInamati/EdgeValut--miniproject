import sqlite3
from datetime import datetime, timezone
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, declarative_base
from backend.config import settings


def utc_now() -> datetime:
    """Return current UTC time as a naive datetime compatible with existing SQLite columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 10.0}
)

@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=FULL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def verify_sqlite_integrity(db_path: str) -> bool:
    """Runs SQLite PRAGMA integrity_check on the given database path."""
    try:
        conn = sqlite3.connect(str(db_path), timeout=5.0)
        try:
            rows = conn.execute("PRAGMA integrity_check;").fetchall()
            return len(rows) == 1 and str(rows[0][0]).lower() == "ok"
        finally:
            conn.close()
    except Exception:
        return False

def ensure_schema_migrations():
    """Lightweight idempotent column additions for existing SQLite databases."""
    with engine.begin() as conn:
        cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(machines);").fetchall()]
        if cols and "active" not in cols:
            conn.exec_driver_sql("ALTER TABLE machines ADD COLUMN active INTEGER NOT NULL DEFAULT 1;")

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
