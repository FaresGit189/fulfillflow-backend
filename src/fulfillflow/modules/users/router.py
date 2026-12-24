from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fulfillflow.auth.security import (
    create_token,
    current_user,
    hash_password,
    verify_password,
)
from fulfillflow.db.session import get_db
from fulfillflow.modules.users.models import User
from fulfillflow.modules.users.schemas import (
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserRead,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=UserRead, status_code=201)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    user = User(
        email=str(payload.email).lower(),
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")

    db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(
        select(User).where(User.email == str(payload.email).lower())
    )
    if user is None or not verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    return TokenResponse(access_token=create_token(user.id))


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(current_user)):
    return user
