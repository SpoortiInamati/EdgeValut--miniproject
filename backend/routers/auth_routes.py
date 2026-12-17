import threading
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func

from backend.database import get_db
from backend.models import User, AuditLog
from backend.schemas import UserCreate, UserLogin, UserResponse, TokenResponse, PasswordChange, UserUpdate
from backend.auth import get_password_hash, verify_password, create_access_token, get_current_user
from backend.supabase_service import supabase_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

def generate_next_employee_id(db: Session) -> str:
    """
    Automatically generates next unique sequential Employee ID:
    EV-1001, EV-1002, EV-1003, ...
    """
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

@router.post("/register", response_model=TokenResponse)
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    email_clean = user_in.email.strip().lower()

    # If user already exists with this email, seamlessly update password & credentials
    existing_user = db.query(User).filter(func.lower(User.email) == email_clean).first()
    if existing_user:
        existing_user.full_name = user_in.full_name.strip()
        existing_user.hashed_password = get_password_hash(user_in.password)
        if user_in.role:
            existing_user.role = user_in.role
        if user_in.department:
            existing_user.department = user_in.department.strip()
        existing_user.status = "Active"
        existing_user.last_login = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        db.commit()
        db.refresh(existing_user)

        # Non-blocking sync to Supabase cloud in background thread
        threading.Thread(
            target=supabase_service.store_employee,
            args=({
                "id": existing_user.id,
                "full_name": existing_user.full_name,
                "employee_id": existing_user.employee_id,
                "email": existing_user.email,
                "password": user_in.password,
                "role": existing_user.role,
                "department": existing_user.department,
                "status": existing_user.status,
                "created_at": datetime.utcnow().isoformat()
            },),
            daemon=True
        ).start()

        token = create_access_token(data={"sub": existing_user.email, "role": existing_user.role})
        return {"access_token": token, "token_type": "bearer", "user": existing_user}

    # Automatically assign Employee ID if not provided, empty, or AUTO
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
        last_login="Just now"
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    # Non-blocking sync to Supabase cloud in background thread
    threading.Thread(
        target=supabase_service.store_employee,
        args=({
            "id": new_user.id,
            "full_name": new_user.full_name,
            "employee_id": new_user.employee_id,
            "email": new_user.email,
            "password": user_in.password,
            "role": new_user.role,
            "department": new_user.department,
            "status": new_user.status,
            "created_at": datetime.utcnow().isoformat()
        },),
        daemon=True
    ).start()

    # Audit log
    audit = AuditLog(
        user_id=new_user.id,
        user_name=new_user.full_name,
        action="USER_REGISTERED",
        target_type="User",
        target_id=str(new_user.id),
        details=f"Registered employee {new_user.employee_id} with role '{new_user.role}'. Synced to Supabase lpznjxutxinxyzuvdhlu."
    )
    db.add(audit)
    db.commit()

    token = create_access_token(data={"sub": new_user.email, "role": new_user.role})
    return {"access_token": token, "token_type": "bearer", "user": new_user}


@router.post("/login", response_model=TokenResponse)
def login(login_in: UserLogin, db: Session = Depends(get_db)):
    ident = login_in.email.strip()

    # Look up by email (case-insensitive) or employee ID
    user = (
        db.query(User)
        .filter(
            (func.lower(User.email) == ident.lower()) |
            (func.upper(User.employee_id) == ident.upper())
        )
        .first()
    )

    if not user or not verify_password(login_in.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials. Please verify your work email / Employee ID and password."
        )

    if user.status != "Active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Please contact plant administrator."
        )

    # If login specified a role session, adjust active session role
    if login_in.role_session and login_in.role_session in [
        "Factory Operator", "Maintenance Engineer", "Production Supervisor", "Plant Manager", "System Administrator"
    ]:
        user.role = login_in.role_session

    user.last_login = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    db.commit()
    db.refresh(user)

    audit = AuditLog(
        user_id=user.id,
        user_name=user.full_name,
        action="USER_LOGIN",
        target_type="User",
        target_id=str(user.id),
        details=f"Logged in as {user.role}"
    )
    db.add(audit)
    db.commit()

    # Non-blocking login audit sync to Supabase in background thread
    threading.Thread(
        target=supabase_service.store_login,
        args=({
            "user_id": user.id,
            "email": user.email,
            "employee_id": user.employee_id,
            "role": user.role,
            "login_time": datetime.utcnow().isoformat(),
            "status": "SUCCESS"
        },),
        daemon=True
    ).start()

    token = create_access_token(data={"sub": user.email, "role": user.role})
    return {"access_token": token, "token_type": "bearer", "user": user}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in."
        )
    return current_user


@router.post("/change-password")
def change_password(
    pwd_in: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required to change password.")

    if not verify_password(pwd_in.old_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password does not match.")

    current_user.hashed_password = get_password_hash(pwd_in.new_password)
    db.commit()
    return {"message": "Password updated successfully."}
