#!/usr/bin/env python3
"""
EdgeVault Full-Stack Application Server
Runs FastAPI backend and serves the frontend seamlessly on port 5000.
"""

import uvicorn
import os
import sys

def main():
    print("=" * 65)
    print(">>> EdgeVault Full-Stack Industrial SaaS Server <<<")
    print("   FastAPI Backend + SQLite + Hybrid RAM Cache + ML Engine")
    print("   URL: http://localhost:5000")
    print("   Swagger API Docs: http://localhost:5000/docs")
    print("=" * 65)

    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=5000,
        reload=False,
        log_level="info",
        access_log=False
    )

if __name__ == "__main__":
    main()
