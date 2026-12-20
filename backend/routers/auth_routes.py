import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.auth import create_access_token, get_current_user, get_password_hash, verify_password
from backend.database import get_db
from backend.models import AuditLog, User
from backend.rate_limit import enforce_auth_rate_limit
from backend.schemas import PasswordChange, TokenResponse, UserCreate, UserLogin, UserResponse
from backend.supabase_service import supabase_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def generate_next_employee_id(db: Session) -> str:
    """Return the next sequential employee ID (EV-1001, EV-1002, ...)."""
    all_users = db.query(User.employee_id).all()
    max_num = 1000
    for (emp_id,) in all_users:
        if emp_id and str(emp_id).upper().startswith("EV-"):
            num_part = str(emp_id)[3:]
            if num_part.isdigit():
                max_num = max(max_num, int(num_part))

    candidate = f"EV-{max_num + 1}"
    while db.query(User).filter(User.employee_id == candidate).first():
        max_num += 1
        candidate = f"EV-{max_num + 1}"
    return candidate


@router.post("/register", response_model=TokenResponse, dependencies=[Depends(enforce_auth_rate_limit)])
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    email_clean = user_in.email.strip().lower()

    existing_user = db.query(User).filter(func.lower(User.email) == email_clean).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    assigned_empid = user_in.employee_id
    if not assigned_empid or assigned_empid.strip() == "" or assigned_empid in ("AUTO", "undefined", "null"):
        assigned_empid = generate_next_employee_id(db)
    elif db.query(User).filter(User.employee_id == assigned_empid).first():
        assigned_empid = generate_next_employee_id(db)

    new_user = User(
        full_name=user_in.full_name.strip(),
        employee_id=assigned_empid,
        email=email_clean,
        hashed_password=get_password_hash(user_in.password),
        role=user_in.role,
        department=(user_in.department or "Operations").strip(),
        status="Active",
        last_login="Just now",
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    if supabase_service.is_configured:
        threading.Thread(
            target=supabase_service.store_employee,
            args=({
                "id": new_user.id,
                "full_name": new_user.full_name,
                "employee_id": new_user.employee_id,
                "email": new_user.email,
                "role": new_user.role,
                "department": new_user.department,
                "status": new_user.status,
                "created_at": _utc_now().isoformat(),
            },),
            daemon=True,
        ).start()

    audit = AuditLog(
        user_id=new_user.id,
        user_name=new_user.full_name,
        action="USER_REGISTERED",
        target_type="User",
        target_id=str(new_user.id),
        details=f"Registered employee {new_user.employee_id} with role '{new_user.role}'.",
    )
    db.add(audit)
    db.commit()

    token = create_access_token(data={"sub": new_user.email, "role": new_user.role})
    return {"access_token": token, "token_type": "bearer", "user": new_user}


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(enforce_auth_rate_limit)])
def login(login_in: UserLogin, db: Session = Depends(get_db)):
    ident = login_in.email.strip()

    user = (
        db.query(User)
        .filter(
            (func.lower(User.email) == ident.lower())
            | (func.upper(User.employee_id) == ident.upper())
        )
        .first()
    )

    if not user or not verify_password(login_in.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials. Verify your email or Employee ID and password.",
        )

    if user.status != "Active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Contact a system administrator.",
        )

    now = _utc_now()
    user.last_login = now.strftime("%Y-%m-%d %H:%M:%S")
    db.commit()
    db.refresh(user)

    audit = AuditLog(
        user_id=user.id,
        user_name=user.full_name,
        action="USER_LOGIN",
        target_type="User",
        target_id=str(user.id),
        details=f"Logged in as {user.role}",
    )
    db.add(audit)
    db.commit()

    if supabase_service.is_configured:
        threading.Thread(
            target=supabase_service.store_login,
            args=({
                "user_id": user.id,
                "email": user.email,
                "employee_id": user.employee_id,
                "role": user.role,
                "login_time": now.isoformat(),
                "status": "SUCCESS",
            },),
            daemon=True,
        ).start()

    token = create_access_token(data={"sub": user.email, "role": user.role})
    return {"access_token": token, "token_type": "bearer", "user": user}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
        )
    return current_user


@router.post("/change-password")
def change_password(
    pwd_in: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required to change password.")

    if not verify_password(pwd_in.old_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password does not match.")

    current_user.hashed_password = get_password_hash(pwd_in.new_password)
    db.commit()
    return {"message": "Password updated successfully."}
