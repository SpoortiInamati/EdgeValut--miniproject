import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from backend.cache import hybrid_cache
from backend.config import settings
from backend.init_db import init_database
from backend.logging_config import configure_logging
from backend.observability import metrics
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

configure_logging()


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


class ResponseHeadersASGIMiddleware:
    """Adds security headers, request ID, timing, no-cache headers, and request metrics."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]
        status_code = 500

        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                headers = list(message.get("headers", []))
                headers.extend([
                    (b"cache-control", b"no-cache, no-store, must-revalidate"),
                    (b"pragma", b"no-cache"),
                    (b"expires", b"0"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"x-request-id", request_id.encode("ascii")),
                    (b"x-process-time-ms", f"{elapsed_ms:.2f}".encode("ascii")),
                ])
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            metrics.record_request(status_code, (time.perf_counter() - start) * 1000.0)


app.add_middleware(ResponseHeadersASGIMiddleware)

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


@app.get("/metrics", include_in_schema=False, response_class=PlainTextResponse)
def prometheus_metrics():
    cache_stats = None
    try:
        cache_stats = {
            "current_entries": hybrid_cache.size() if hasattr(hybrid_cache, "size") else None,
            "hits": getattr(hybrid_cache, "hit_count", None),
            "misses": getattr(hybrid_cache, "miss_count", None),
            "evictions": getattr(hybrid_cache, "eviction_count", None),
        }
    except Exception:
        cache_stats = None
    return PlainTextResponse(
        content=metrics.render_prometheus(cache_stats),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
