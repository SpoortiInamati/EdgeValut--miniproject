from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import User, AuditLog
from backend.schemas import UserCreate, UserLogin, UserResponse, TokenResponse, PasswordChange, UserUpdate
from backend.auth import get_password_hash, verify_password, create_access_token, get_current_user

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

@router.post("/register", response_model=TokenResponse)
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    # Check existing email
    existing_user = db.query(User).filter(User.email == user_in.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this work email already exists."
        )

    # Check employee ID
    existing_emp = db.query(User).filter(User.employee_id == user_in.employee_id).first()
    if existing_emp:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this Employee ID already exists."
        )

    # Prevent self-assigning System Administrator without permission
    if user_in.role == "System Administrator":
        admin_count = db.query(User).filter(User.role == "System Administrator").count()
        if admin_count > 0:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot register as System Administrator. Contact existing IT administrator."
            )

    new_user = User(
        full_name=user_in.full_name,
        employee_id=user_in.employee_id,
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

    # Audit log
    audit = AuditLog(
        user_id=new_user.id,
        user_name=new_user.full_name,
        action="USER_REGISTERED",
        target_type="User",
        target_id=str(new_user.id),
        details=f"Registered account with role '{new_user.role}'."
    )
    db.add(audit)
    db.commit()

    token = create_access_token(data={"sub": new_user.email, "role": new_user.role})
    return {"access_token": token, "token_type": "bearer", "user": new_user}


@router.post("/login", response_model=TokenResponse)
def login(login_in: UserLogin, db: Session = Depends(get_db)):
    # Look up by email or employee ID
    user = (
        db.query(User)
        .filter((User.email == login_in.email) | (User.employee_id == login_in.email))
        .first()
    )

    if not user or not verify_password(login_in.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials. Please verify work email and password."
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

    token = create_access_token(data={"sub": user.email, "role": user.role})
    return {"access_token": token, "token_type": "bearer", "user": user}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    if not current_user:
        # Return fallback demo operator if unauthenticated
        return {
            "id": 1,
            "full_name": "Avery Morgan",
            "email": "avery@edgevault.io",
            "employee_id": "EV-2048",
            "role": "Factory Operator",
            "department": "Shift A • Plant Floor",
            "status": "Active",
            "last_login": "Just now",
            "created_at": datetime.utcnow()
        }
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
