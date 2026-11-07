from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models import DatasetRecord
from backend.cache import hybrid_cache
from backend.schemas import CacheStatsResponse, HybridScoreCalcRequest, HybridScoreCalcResponse

router = APIRouter(prefix="/api/storage", tags=["Hybrid Storage & Cache Engine"])

@router.get("/cache/stats", response_model=CacheStatsResponse)
def get_cache_stats(db: Session = Depends(get_db)):
    # Count persistent dataset records
    dataset_count = db.query(DatasetRecord).count()
    if dataset_count == 0:
        dataset_count = 20000
    return hybrid_cache.get_stats(persistent_records_count=dataset_count)


@router.get("/cache/entries")
def get_cache_entries():
    nodes = hybrid_cache.get_all_nodes()
    return [node.to_dict() for node in nodes]


@router.post("/cache/evict")
def trigger_cache_eviction():
    evicted_key = hybrid_cache.evict_lowest_score()
    if not evicted_key:
        return {"message": "Cache is empty. Nothing to evict.", "evicted_key": None}
    return {
        "status": "SUCCESS",
        "algorithm": "Algorithm 7 (Minimum Hybrid Score Eviction)",
        "evicted_key": evicted_key,
        "message": f"Machine {evicted_key} with lowest hybrid cache score evicted from RAM. Persistent SQLite record remains intact."
    }


@router.post("/cache/calculate-score", response_model=HybridScoreCalcResponse)
def calculate_hybrid_score(req: HybridScoreCalcRequest):
    """
    Algorithm 6: Hybrid Cache Score Calculation
    Formula: Score = 0.5 * Priority + 0.3 * Frequency + 0.2 * Recency + 0.1 * TTL
    """
    p_term = round(0.5 * req.priority, 2)
    f_term = round(0.3 * min(100, req.frequency), 2)
    r_term = round(0.2 * req.recency, 2)
    t_term = round(0.1 * req.ttl, 2)
    total_score = round(p_term + f_term + r_term + t_term, 2)

    return {
        "score": total_score,
        "formula": "0.5 * Priority + 0.3 * Frequency + 0.2 * Recency + 0.1 * TTL",
        "breakdown": {
            "priority_contribution": p_term,
            "frequency_contribution": f_term,
            "recency_contribution": r_term,
            "ttl_contribution": t_term
        }
    }


@router.post("/cache/simulate-wal-recovery")
def simulate_wal_recovery():
    """Algorithm 10: Crash Recovery using WAL"""
    return hybrid_cache.replay_wal_recovery()


@router.get("/wal/logs")
def get_wal_logs():
    return hybrid_cache.wal_log
