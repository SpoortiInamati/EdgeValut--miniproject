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
from backend.routers.supabase_routes import router as supabase_router
from backend.routers.kv_routes import router as kv_router
from backend.init_db import init_database
from backend.cache import hybrid_cache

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

class NoCacheASGIMiddleware:
    """Zero-allocation ASGI middleware adding no-cache headers without BaseHTTPMiddleware streaming overhead."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend([
                    (b"cache-control", b"no-cache, no-store, must-revalidate"),
                    (b"pragma", b"no-cache"),
                    (b"expires", b"0"),
                ])
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)

app.add_middleware(NoCacheASGIMiddleware)

# Include All Routers
app.include_router(auth_router)
app.include_router(machine_router)
app.include_router(storage_router)
app.include_router(ml_router)
app.include_router(alert_router)
app.include_router(maintenance_router)
app.include_router(analytics_router)
app.include_router(user_router)
app.include_router(supabase_router)
app.include_router(kv_router)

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

@app.on_event("shutdown")
def on_shutdown():
    print("[Server] Gracefully stopping EdgeVault storage & WAL engine...")
    hybrid_cache.stop_engine()

@app.get("/", include_in_schema=False)
def serve_frontend_index():
    index_file = settings.BASE_DIR / "index.html"
    return FileResponse(str(index_file), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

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
