from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import User
from backend.supabase_service import supabase_service

router = APIRouter(prefix="/api/supabase", tags=["Supabase Integration"])


class SupabaseKeyUpdate(BaseModel):
    api_key: str


@router.get("/status")
def get_supabase_status():
    """Return current Supabase sync status and local ledger counts."""
    return supabase_service.get_status()


@router.post("/config")
def update_supabase_key(req: SupabaseKeyUpdate):
    """Set or update the Supabase API key at runtime."""
    key = req.api_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="API key cannot be empty.")
    supabase_service.set_key(key)
    return {
        "status": "SUCCESS",
        "message": "Supabase API key updated.",
        "has_key": True,
    }


@router.post("/sync-now")
def trigger_supabase_sync(db: Session = Depends(get_db)):
    """Push registered employees and buffered login logs to Supabase."""
    users = db.query(User).all()
    user_list = [
        {
            "id": u.id,
            "full_name": u.full_name,
            "employee_id": u.employee_id,
            "email": u.email,
            "role": u.role,
            "department": u.department,
            "status": u.status,
            "created_at": u.created_at.isoformat() if getattr(u, "created_at", None) else None,
        }
        for u in users
    ]
    res = supabase_service.sync_all_to_cloud(user_list)
    return {
        "status": "SUCCESS",
        "project_id": supabase_service.project_id,
        "supabase_url": supabase_service.base_url,
        "sync_results": res,
    }
