from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.cache import hybrid_cache
from backend.config import settings
from backend.init_db import init_database
from backend.routers.alert_routes import router as alert_router
from backend.routers.analytics_routes import router as analytics_router
from backend.routers.auth_routes import router as auth_router
from backend.routers.kv_routes import router as kv_router
from backend.routers.machine_routes import router as machine_router
from backend.routers.maintenance_routes import router as maintenance_router
from backend.routers.ml_routes import router as ml_router
from backend.routers.storage_routes import router as storage_router
from backend.routers.supabase_routes import router as supabase_router
from backend.routers.user_routes import router as user_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_database()
    try:
        yield
    finally:
        hybrid_cache.stop_engine()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=(
        "Industrial machine monitoring and predictive maintenance API backed by "
        "SQLite, a segmented in-memory cache with CRC32 WAL persistence, and a "
        "Random Forest / Isolation Forest scoring engine."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

allow_wildcard = "*" in settings.ALLOWED_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=not allow_wildcard,
    allow_methods=["*"],
    allow_headers=["*"],
)


class NoCacheASGIMiddleware:
    """Adds no-cache headers at the ASGI layer without BaseHTTPMiddleware buffering."""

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

css_dir = settings.BASE_DIR / "css"
js_dir = settings.BASE_DIR / "js"

if css_dir.exists():
    app.mount("/css", StaticFiles(directory=str(css_dir)), name="css")

if js_dir.exists():
    app.mount("/js", StaticFiles(directory=str(js_dir)), name="js")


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
        "database": "SQLite (WAL mode)",
        "cache": "In-memory FNV-1a HashMap with segmented LRU",
        "ml_engine": "Random Forest + Isolation Forest (0.6R + 0.4A)",
    }
