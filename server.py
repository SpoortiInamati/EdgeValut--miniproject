#!/usr/bin/env python3
"""Entry point for running the EdgeVault FastAPI backend and static frontend."""

import os

import uvicorn


def main() -> None:
    host = os.getenv("EDGEVAULT_HOST", "127.0.0.1")
    port = int(os.getenv("PORT") or os.getenv("EDGEVAULT_PORT", "5000"))
    print(f"EdgeVault listening on http://{host}:{port} (docs: /docs)")

    uvicorn.run(
        "backend.main:app",
        host=host,
        port=port,
        reload=False,
        log_level="info",
        access_log=False,
    )


if __name__ == "__main__":
    main()
