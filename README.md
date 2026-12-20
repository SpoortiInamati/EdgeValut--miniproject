# EdgeVault

[![CI](https://github.com/SpoortiInamati/EdgeValut--miniproject/actions/workflows/ci.yml/badge.svg)](https://github.com/SpoortiInamati/EdgeValut--miniproject/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Persistent in-memory key-value cache and predictive maintenance web application for industrial pump and rotating-equipment telemetry.

Developed as a CSE Mini Project (Theme 7: In-Memory Key-Value Store with Persistence and Eviction) at KLE Technological University, Hubballi, Team 9, guided by Prof. Priydarshini Patil.

## Architecture

EdgeVault separates volatile primary memory (in-process cache) from durable secondary storage (write-ahead log and SQLite), with an asynchronous ML scoring layer that advises cache retention priority without mutating cache pointers directly.

```mermaid
flowchart TD
    Clients["Sensors & Operator UI"] --> API["FastAPI Backend (backend/main.py)"]
    API --> Cache["HybridStorageCache (backend/cache.py)\nFNV-1a HashMap + high_lru / normal_lru"]
    API --> ML["MLEngine (backend/ml_engine.py)\nRandom Forest + Isolation Forest"]
    Cache --> WAL["Wal (backend/wal_persistence.py)\nLSN + CRC32 + length/escape framing + os.fsync()"]
    WAL --> SQLite["SqliteStorageBridge -> edgevault.db (WAL mode)"]
    SQLite -.->|"Startup replay / snapshot fallback"| Cache
    ML -.->|"Hybrid risk H(x) = 0.6*R + 0.4*A -> priority 0..10"| Cache
```

### Engine Ownership

| Member | Engine | Responsibilities |
| :--- | :--- | :--- |
| Spoorti Inamati | ML | Random Forest + Isolation Forest training/inference, `H(x) = 0.6*R(x) + 0.4*A(x)` priority scoring |
| Chandana Naik | OS / Ingress | FastAPI request ingress, worker threads, lock ordering, audit logging |
| Pramod | DSA / Cache | FNV-1a 64-bit chained HashMap (0.75 load-factor rehashing), segmented `high_lru`/`normal_lru` lists, TTL expiry, score-based eviction |
| Bheemangouda | DBMS / Persistence | CRC32 write-ahead log with `os.fsync()`, SQLite WAL mode, snapshot fallback, crash replay |

### Key Design Details

- **HashMap (`backend/cache.py`)**: Separate-chaining table hashed with 64-bit FNV-1a and automatic rehashing at 0.75 load factor.
- **Segmented LRU**: Nodes are partitioned between `high_lru` (capped at 30% of capacity, demoted on overflow) and `normal_lru`, with lazy TTL expiration and a watermark reaper (HIGH 90% / LOW 80%).
- **Normalized eviction weights**: The 5 : 3 : 2 : 1 ratio (`priority`, `frequency`, `recency`, `ttl`) is normalized to sum strictly to `1.0` (`W_P`, `W_F`, `W_R`, `W_T`).
- **Write-ahead log (`backend/wal_persistence.py`)**: Each record carries an LSN, CRC32 checksum, and escaped/length-safe framing, flushed via `os.fsync()`. Torn tails are truncated safely on recovery; clean shutdown markers are distinguished from crashes.
- **Lock ordering**: Strictly ascending order (`registry_lock` -> `cache_lock` -> `touch_lock`/`queue_lock` -> `wal.lock` -> `db_bridge.lock`) with explicit acquire timeouts.
- **ML metrics (`backend/models_ml/ml_metrics.json`)**: Evaluated on a 4,000-record holdout split from 20,000 pump telemetry records: accuracy `0.934`, precision `0.890`, recall `0.784`, F1 `0.833` (TN `3072`, FP `82`, FN `183`, TP `663`).

## Quick Start

Requires Python 3.11+ (matches the bundled `scikit-learn==1.9.1` model artifacts under `backend/models_ml/`).

```bash
git clone https://github.com/SpoortiInamati/EdgeValut--miniproject.git
cd EdgeValut--miniproject

python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env   # optional; set EDGEVAULT_SECRET_KEY for stable JWTs
python server.py
```

Open `http://127.0.0.1:5000` for the web UI, or `http://127.0.0.1:5000/docs` for interactive OpenAPI documentation.

### Deployment

- **Live UI preview (GitHub Pages):** [https://spoortiinamati.github.io/EdgeValut--miniproject/](https://spoortiinamati.github.io/EdgeValut--miniproject/)
  Because GitHub Pages only serves static files, it automatically detects when no FastAPI backend is reachable and offers **Explore Interactive Preview** using bundled sample data (`js/data.js`).
- **Full-stack app (FastAPI + SQLite + WAL + ML):** Deploy via [render.yaml](render.yaml) (Render Blueprint, Docker runtime) or any Docker host using [Dockerfile](Dockerfile).

```bash
docker build -t edgevault .
docker run --rm -p 5000:5000 -e EDGEVAULT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" edgevault
```

On cloud hosts, set `EDGEVAULT_SECRET_KEY` and `EDGEVAULT_DATA_DIR` (defaults to `/app/data` in the container). `server.py` reads the standard `PORT` environment variable automatically. Attach a persistent volume at `EDGEVAULT_DATA_DIR` if you want `edgevault.db` and `edgevault.wal` to persist across container restarts.

On startup, `backend.init_db.init_database()` verifies SQLite integrity (with snapshot fallback), creates tables, loads the pre-trained joblib models under `backend/models_ml/`, and seeds sample fleet machines from `seed_data.json`. No default user accounts are pre-seeded; register an account through the UI or `POST /api/auth/register`.

### Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `EDGEVAULT_SECRET_KEY` | ephemeral random per process | Secret used to sign and verify JWTs |
| `EDGEVAULT_ALLOWED_ORIGINS` | `http://localhost:5000,http://127.0.0.1:5000` | Comma-separated CORS allow-list |
| `EDGEVAULT_HOST` | `127.0.0.1` | Bind host for `server.py` |
| `EDGEVAULT_PORT` | `5000` | Bind port for `server.py` |
| `EDGEVAULT_DATA_DIR` | repository root | Directory for SQLite DB, WAL, exports, and snapshots |
| `EDGEVAULT_REQUIRE_AUTH` | `false` | Set `true` in production to return `401` when no Bearer token is provided |
| `EDGEVAULT_AUTH_RATE_LIMIT` | `20` | Max login/register attempts per client IP per minute |
| `EDGEVAULT_LOG_LEVEL` | `INFO` | Application log level |
| `EDGEVAULT_LOG_FORMAT` | `text` | Log output format (`text` or `json`) |
| `SUPABASE_PROJECT_ID` | unset | Optional Supabase project ID for user/login sync |
| `SUPABASE_URL` | derived from project ID | Optional Supabase base URL |
| `SUPABASE_ANON_KEY` | unset | Optional Supabase anon key |
| `SUPABASE_SERVICE_ROLE_KEY` | unset | Optional Supabase service role key |

## API Overview

| Group | Endpoints |
| :--- | :--- |
| Health & Metrics | `GET /health`, `GET /metrics` (Prometheus text format) |
| Auth | `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/change-password` |
| Machines | `GET /api/machines`, `POST /api/machines`, `GET /api/machines/{id}`, `POST /api/machines/{id}/readings`, `GET /api/machines/{id}/history`, `DELETE /api/machines/{id}` |
| Storage | `GET /api/storage/cache/stats`, `POST /api/storage/cache/evict`, `GET /api/storage/wal/logs` |
| KV CLI | `POST /api/kv/execute` |
| ML | `POST /api/ml/predict`, `GET /api/ml/metrics` |
| Alerts | `GET /api/alerts`, `POST /api/alerts/manual-report`, `POST /api/alerts/{id}/resolve` |
| Maintenance | `GET /api/maintenance/tasks`, `POST /api/maintenance/tasks` |
| Analytics | `GET /api/analytics/...` |
| Users | `GET /api/users`, `POST /api/users`, `PUT /api/users/{id}` |
| Supabase (optional) | `GET /api/supabase/status`, `POST /api/supabase/config`, `POST /api/supabase/sync-now` |

## Testing and Scripts

```bash
# Install dev/test dependencies
pip install -r requirements-dev.txt

# Run unit tests (stdlib only; no extra deps required)
python -m unittest tests/test_core_unit.py

# Run the full pytest reliability, WAL, concurrency, and ingestion suite
python -m pytest tests/

# Run syntax checks
python -m compileall -q backend scripts tests server.py kv_cli.py generate_data.py retrain_ml_models.py demonstrate_cache_engine.py test_backend.py test_ds_db_engine.py verify_ml_live.py
node --check js/api.js
node --check js/app.js
node --check js/data.js
```

Utility scripts:

- `demonstrate_cache_engine.py [--auto]`: interactive walkthrough of RAM cache hit, eviction, SQLite fallback warm-up, and WAL replay.
- `kv_cli.py`: CLI client for cache KV commands.
- `scripts/bench_get.py`: read-path latency benchmark.
- `retrain_ml_models.py`: retrains the Random Forest and Isolation Forest models and updates `backend/models_ml/ml_metrics.json`.
- `verify_ml_live.py` / `test_backend.py`: smoke scripts against a running server (`EDGEVAULT_BASE_URL` defaults to `http://127.0.0.1:5000`).

## Repository Layout

```text
.
├── .github/workflows/ci.yml      # Python & JS syntax checks + pytest CI
├── backend/
│   ├── models_ml/                # Saved joblib models and ml_metrics.json
│   ├── routers/                  # FastAPI route modules (auth, machines, storage, kv, ml, alerts, maintenance, analytics, users, supabase)
│   ├── auth.py                   # PBKDF2-HMAC-SHA256 hashing (with legacy sha256$ verification) and JWT helpers
│   ├── cache.py                  # FNV-1a HashMap, segmented LRU, TTL reaper, hybrid eviction coordinator
│   ├── config.py                 # Environment-backed application settings
│   ├── database.py               # SQLAlchemy engine, SQLite WAL pragmas, integrity check
│   ├── init_db.py                # DB bootstrap, snapshot fallback, seed loader
│   ├── main.py                   # FastAPI app, lifespan hook, CORS and no-cache middleware
│   ├── ml_engine.py              # Model loading, scaling, hybrid risk scoring
│   ├── models.py                 # SQLAlchemy ORM models
│   ├── schemas.py                # Pydantic request/response schemas
│   ├── supabase_service.py       # Optional Supabase ledger and REST sync client
│   └── wal_persistence.py        # CRC32 WAL, SQLite bridge, checkpointing, event log
├── css/app.css                   # Frontend stylesheet
├── js/
│   ├── api.js                    # Fetch client with JWT handling
│   ├── app.js                    # Role-based SPA controller
│   └── data.js                   # Seed fallback telemetry for offline preview
├── scripts/bench_get.py          # GET latency benchmark
├── tests/
│   ├── test_core_unit.py         # Stdlib-runnable unit tests for WAL and config
│   └── test_edgevault_reliability.py  # Pytest durability, concurrency, and recovery suite
├── index.html                    # Single-page app entry point
├── pyproject.toml                # Project metadata, pytest and ruff config
├── requirements.txt              # Runtime dependencies
├── requirements-dev.txt          # Development/test dependencies
├── seed_data.json                # Initial machine seed records
├── server.py                     # Uvicorn launcher
└── LICENSE                       # MIT License
```

## Contributing and Security

- See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup and PR checks.
- See [SECURITY.md](SECURITY.md) for deployment guidance and reporting vulnerabilities.

## License

MIT — see [LICENSE](LICENSE).
