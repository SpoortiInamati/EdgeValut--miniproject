from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import User
from backend.supabase_service import supabase_service

router = APIRouter(prefix="/api/supabase", tags=["Supabase Integration"])

class SupabaseKeyUpdate(BaseModel):
    api_key: str

@router.get("/status")
def get_supabase_status():
    """Returns the current Supabase cloud sync status for project lpznjxutxinxyzuvdhlu"""
    return supabase_service.get_status()

@router.post("/config")
def update_supabase_key(req: SupabaseKeyUpdate):
    """Sets or updates the Supabase anon / service role key for project lpznjxutxinxyzuvdhlu"""
    if not req.api_key.strip():
        raise HTTPException(status_code=400, detail="API key cannot be empty.")
    supabase_service.set_key(req.api_key.strip())
    return {
        "status": "SUCCESS",
        "message": "Supabase API key updated successfully for project lpznjxutxinxyzuvdhlu",
        "has_key": True
    }

@router.post("/sync-now")
def trigger_supabase_sync(db: Session = Depends(get_db)):
    """Pushes all registered employees and login audit records to Supabase tables"""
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
            "created_at": u.created_at.isoformat() if hasattr(u, "created_at") and u.created_at else None
        }
        for u in users
    ]
    res = supabase_service.sync_all_to_cloud(user_list)
    return {
        "status": "SUCCESS",
        "project_id": supabase_service.project_id,
        "supabase_url": supabase_service.base_url,
        "sync_results": res
    }
