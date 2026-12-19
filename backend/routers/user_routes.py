from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, get_password_hash
from backend.database import get_db
from backend.models import AuditLog, User
from backend.routers.auth_routes import generate_next_employee_id
from backend.schemas import UserCreate, UserResponse, UserUpdate
from backend.supabase_service import supabase_service

router = APIRouter(prefix="/api/users", tags=["User Management"])

@router.get("", response_model=List[UserResponse])
def get_users(db: Session = Depends(get_db)):
    return db.query(User).all()


@router.post("", response_model=UserResponse)
def create_user(
    user_in: UserCreate,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Check permissions if authenticated
    if current_user and current_user.role != "System Administrator":
        raise HTTPException(status_code=403, detail="Only System Administrators can register users directly.")

    existing_email = db.query(User).filter(User.email == user_in.email).first()
    if existing_email:
        raise HTTPException(status_code=400, detail="User with this email already exists.")

    assigned_empid = user_in.employee_id
    if not assigned_empid or assigned_empid.strip() == "" or assigned_empid in ("AUTO", "undefined", "null"):
        assigned_empid = generate_next_employee_id(db)
    else:
        existing_emp = db.query(User).filter(User.employee_id == assigned_empid).first()
        if existing_emp:
            assigned_empid = generate_next_employee_id(db)

    new_user = User(
        full_name=user_in.full_name,
        employee_id=assigned_empid,
        email=user_in.email,
        hashed_password=get_password_hash(user_in.password),
        role=user_in.role,
        department=user_in.department or "Operations",
        status="Active",
        last_login="Never"
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    if supabase_service.is_configured:
        supabase_service.store_employee({
            "id": new_user.id,
            "full_name": new_user.full_name,
            "employee_id": new_user.employee_id,
            "email": new_user.email,
            "role": new_user.role,
            "department": new_user.department,
            "status": new_user.status,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })

    audit = AuditLog(
        user_name=current_user.full_name if current_user else "System Admin",
        action="USER_CREATED",
        target_type="User",
        target_id=str(new_user.id),
        details=f"Created user {new_user.full_name} ({new_user.employee_id}) with role {new_user.role}.",
    )
    db.add(audit)
    db.commit()

    return new_user


@router.put("/{id}", response_model=UserResponse)
def update_user(
    id: int,
    user_in: UserUpdate,
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(User.id == id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if user_in.full_name is not None:
        user.full_name = user_in.full_name
    if user_in.email is not None:
        user.email = user_in.email
    if user_in.role is not None:
        user.role = user_in.role
    if user_in.department is not None:
        user.department = user_in.department
    if user_in.status is not None:
        user.status = user_in.status

    db.commit()
    db.refresh(user)
    return user


@router.put("/{id}/status")
def toggle_user_status(
    id: int,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if current_user and current_user.role != "System Administrator":
        raise HTTPException(status_code=403, detail="Only System Administrators can update user status.")

    user = db.query(User).filter(User.id == id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    user.status = "Inactive" if user.status == "Active" else "Active"
    db.commit()
    return {"message": f"User status changed to {user.status}.", "status": user.status}


@router.delete("/{id}")
def delete_user(
    id: int,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if current_user and current_user.role != "System Administrator":
        raise HTTPException(status_code=403, detail="Only System Administrators can delete users.")

    user = db.query(User).filter(User.id == id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    user_name = user.full_name
    # Deleting user preserves all machine and maintenance records as required!
    db.delete(user)
    db.commit()

    audit = AuditLog(
        user_name=current_user.full_name if current_user else "System Admin",
        action="USER_DELETED",
        target_type="User",
        target_id=str(id),
        details=f"Deleted user {user_name}. Associated machine telemetry and maintenance records preserved."
    )
    db.add(audit)
    db.commit()

    return {"message": f"User {user_name} deleted successfully."}
