import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from backend.config import settings
from backend.routers.auth_routes import router as auth_router
from backend.routers.machine_routes import router as machine_router
from backend.routers.storage_routes import router as storage_router
from backend.routers.ml_routes import router as ml_router
from backend.routers.alert_routes import router as alert_router
from backend.routers.maintenance_routes import router as maintenance_router
from backend.routers.analytics_routes import router as analytics_router
from backend.routers.user_routes import router as user_router
from backend.init_db import init_database

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Full-Stack Industrial Machine Monitoring and Predictive Maintenance Backend Engine with Hybrid Cache (Algorithms 5-10) and Machine Learning (Random Forest + Isolation Forest on 20,000 Dataset).",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Enable CORS for all origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include All Routers
app.include_router(auth_router)
app.include_router(machine_router)
app.include_router(storage_router)
app.include_router(ml_router)
app.include_router(alert_router)
app.include_router(maintenance_router)
app.include_router(analytics_router)
app.include_router(user_router)

# Mount Static Directories for Frontend
css_dir = settings.BASE_DIR / "css"
js_dir = settings.BASE_DIR / "js"

if css_dir.exists():
    app.mount("/css", StaticFiles(directory=str(css_dir)), name="css")

if js_dir.exists():
    app.mount("/js", StaticFiles(directory=str(js_dir)), name="js")

@app.on_event("startup")
def on_startup():
    print("[Server] Starting EdgeVault full-stack engine...")
    init_database()

@app.get("/", include_in_schema=False)
def serve_frontend_index():
    index_file = settings.BASE_DIR / "index.html"
    return FileResponse(str(index_file))

@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "HEALTHY",
        "service": "EdgeVault Backend Engine",
        "version": settings.VERSION,
        "database": "SQLite Persistent (edgevault.db)",
        "cache": "In-Memory Chained HashMap (Algorithms 5-10)",
        "ml_engine": "Random Forest + Isolation Forest (Hybrid 0.6R + 0.4A)"
    }
