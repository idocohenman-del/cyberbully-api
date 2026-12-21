from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..schemas import RegisterRequest, LoginRequest, TokenResponse, FCMTokenUpdate
from ..auth_utils import hash_password, verify_password, create_token
from ..dependencies import get_current_user
from ..security import hit, id_hash, id_last3, rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=201,
             dependencies=[Depends(rate_limit("register", 5, 600))])
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    if body.role not in ("guardian", "child"):
        raise HTTPException(400, "role must be 'guardian' or 'child'")
    if db.query(User).filter(func.lower(User.email) == body.email).first():
        raise HTTPException(409, "email already registered")

    user = User(
        email=body.email,
        password_hash=hash_password(body.password),
        role=body.role,
        first_name=body.first_name.strip(),
        last_name=body.last_name.strip(),
        id_number=id_hash(body.id_number),
        id_last3=id_last3(body.id_number),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return TokenResponse(
        access_token=create_token(user.id, user.role),
        role=user.role,
        user_id=user.id,
    )


@router.post("/login", response_model=TokenResponse,
             dependencies=[Depends(rate_limit("login", 10, 300))])
def login(body: LoginRequest, db: Session = Depends(get_db)):
    # per-account limit too, so rotating IPs can't brute-force one password
    hit(("login_email", body.email.strip().lower()), 10, 900)
    user = db.query(User).filter(func.lower(User.email) == body.email.strip().lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "invalid credentials")

    return TokenResponse(
        access_token=create_token(user.id, user.role),
        role=user.role,
        user_id=user.id,
    )


@router.put("/fcm-token", status_code=200)
def update_fcm_token(
    body: FCMTokenUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(User).filter(User.id == current_user.id).update({"fcm_token": body.fcm_token})
    db.commit()
    return {"status": "updated"}
