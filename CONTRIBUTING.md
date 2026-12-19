# Contributing

Thanks for contributing to EdgeVault.

## Development Setup

```bash
git clone https://github.com/SpoortiInamati/EdgeValut--miniproject.git
cd EdgeValut--miniproject
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
```

## Making Changes

1. Create a branch from `main` for a single focused fix or feature.
2. Keep changes scoped to the relevant engine (`backend/cache.py`, `backend/wal_persistence.py`, `backend/ml_engine.py`, `backend/routers/`, or `js/`).
3. Respect the global lock acquisition order documented at the top of `backend/cache.py` (`registry_lock` -> `cache_lock` -> `touch_lock`/`queue_lock` -> `wal.lock` -> `db_bridge.lock`).
4. Never commit `.env`, API keys, SQLite databases (`*.db`), or runtime WAL files (`*.wal`).

## Verification Before Opening a PR

```bash
python -m compileall -q backend scripts tests server.py kv_cli.py generate_data.py retrain_ml_models.py demonstrate_cache_engine.py test_backend.py test_ds_db_engine.py verify_ml_live.py
node --check js/api.js
node --check js/app.js
node --check js/data.js
python -m pytest tests/
```

All checks above run automatically in GitHub Actions on Python 3.11 and 3.12.
