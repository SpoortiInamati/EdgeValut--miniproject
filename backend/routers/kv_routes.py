from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.cache import hybrid_cache

router = APIRouter(prefix="/api/kv", tags=["In-Memory Key-Value Store Engine (E2)"])

class KVCommandRequest(BaseModel):
    command: str

class KVSetRequest(BaseModel):
    key: str
    value: Any
    ttl_seconds: Optional[int] = 3600
    priority: Optional[float] = 5.0

@router.post("/command")
def execute_command(req: KVCommandRequest, db: Session = Depends(get_db)):
    """
    Executes an In-Memory Key-Value command:
    PING, SET, GET, DEL, EXISTS, TTL, EXPIRE, KEYS, DBSIZE, FLUSHDB, INFO, EVICT, RECOVER
    """
    return hybrid_cache.execute_kv_command(req.command, db=db)

@router.get("/info")
def get_kv_info():
    """Returns engine INFO statistics"""
    return hybrid_cache.kv_info()

@router.get("/keys")
def get_kv_keys(pattern: str = Query("*")):
    """Returns list of active keys stored in Primary RAM Cache"""
    return {
        "keys": hybrid_cache.kv_keys(pattern),
        "dbsize": hybrid_cache.kv_dbsize()
    }

@router.get("/get/{key}")
def get_kv_key(key: str, db: Session = Depends(get_db)):
    """
    GET key with latency and storage source (Primary RAM vs Secondary SQLite)
    """
    val, source, latency_ms = hybrid_cache.kv_get(key, db=db)
    if val is None:
        raise HTTPException(status_code=404, detail=f"Key '{key}' not found in cache or persistent storage")
    return {
        "key": key,
        "value": val,
        "source": source,
        "latency_ms": latency_ms,
        "ttl_remaining_seconds": hybrid_cache.kv_ttl(key)
    }

@router.post("/set")
def set_kv_key(req: KVSetRequest):
    """
    SET key value [EX ttl_seconds] [PRIORITY priority]
    Stores in Primary RAM and creates WAL journal record for SQLite persistence.
    """
    status = hybrid_cache.kv_set(req.key, req.value, ex=req.ttl_seconds, priority=req.priority)
    return {
        "status": status,
        "key": req.key,
        "ttl_seconds": req.ttl_seconds,
        "priority": req.priority,
        "message": f"Key '{req.key}' stored in Primary RAM Cache and indexed for SQLite persistence."
    }

@router.delete("/del/{key}")
def delete_kv_key(key: str):
    """DEL key from Primary RAM cache"""
    count = hybrid_cache.kv_del(key)
    return {
        "deleted": count,
        "message": f"Key '{key}' deleted from Primary RAM Cache." if count else f"Key '{key}' was not found."
    }
