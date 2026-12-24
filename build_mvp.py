from pathlib import Path

ROOT = Path("src/fulfillflow")


def write(relative_path, content):
    path = ROOT / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.strip() + "\n")
    print("Created:", path)


# 1. Authentication utilities
write("auth/security.py", '''
import hashlib
import hmac
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from fulfillflow.db.session import get_db
from fulfillflow.modules.users.models import User

bearer = HTTPBearer()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt, 600_000
    )
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split(":")
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), 600_000
        )
        return hmac.compare_digest(actual, bytes.fromhex(digest_hex))
    except (ValueError, TypeError):
        return False


def create_token(user_id: uuid.UUID) -> str:
    secret = os.environ["JWT_SECRET_KEY"]
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iat": now,
            "exp": now + timedelta(hours=8),
        },
        secret,
        algorithm="HS256",
    )


def current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    try:
        payload = jwt.decode(
            credentials.credentials,
            os.environ["JWT_SECRET_KEY"],
            algorithms=["HS256"],
        )
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid token")

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="User not found")
    return user
''')


# 2. Extend User with password storage
path = ROOT / "modules/users/models.py"
content = path.read_text()

if "password_hash" not in content:
    content = content.rstrip() + '''

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
'''
    path.write_text(content)
    print("Updated:", path)


# 3. User API schemas
write("modules/users/schemas.py", '''
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
''')


# 4. User registration and login
write("modules/users/router.py", '''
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
''')


# 5. Organization membership schemas
write("modules/organizations/membership_schemas.py", '''
import uuid

from pydantic import BaseModel, ConfigDict, Field


class MembershipCreate(BaseModel):
    user_id: uuid.UUID
    role: str = Field(pattern="^(owner|member)$")


class MembershipRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: str
''')


# 6. Organization API with access control
write("modules/organizations/router.py", '''
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fulfillflow.auth.security import current_user
from fulfillflow.db.session import get_db
from fulfillflow.modules.organizations.membership_models import (
    OrganizationMembership,
)
from fulfillflow.modules.organizations.membership_schemas import (
    MembershipCreate,
    MembershipRead,
)
from fulfillflow.modules.organizations.models import Organization
from fulfillflow.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationRead,
)
from fulfillflow.modules.users.models import User

router = APIRouter(prefix="/organizations", tags=["organizations"])


def require_membership(db, organization_id, user, owner=False):
    membership = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user.id,
        )
    )
    if membership is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    if owner and membership.role != "owner":
        raise HTTPException(status_code=403, detail="Owner access required")
    return membership


@router.post("", response_model=OrganizationRead, status_code=201)
def create_organization(
    payload: OrganizationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    organization = Organization(name=payload.name, slug=payload.slug)
    db.add(organization)
    db.flush()

    db.add(
        OrganizationMembership(
            organization_id=organization.id,
            user_id=user.id,
            role="owner",
        )
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Organization slug exists")

    db.refresh(organization)
    return organization


@router.get("/{organization_id}", response_model=OrganizationRead)
def get_organization(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    require_membership(db, organization_id, user)
    return db.get(Organization, organization_id)


@router.post(
    "/{organization_id}/memberships",
    response_model=MembershipRead,
    status_code=201,
)
def add_member(
    organization_id: uuid.UUID,
    payload: MembershipCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    require_membership(db, organization_id, user, owner=True)

    if db.get(User, payload.user_id) is None:
        raise HTTPException(status_code=404, detail="User not found")

    membership = OrganizationMembership(
        organization_id=organization_id,
        user_id=payload.user_id,
        role=payload.role,
    )
    db.add(membership)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Membership already exists")

    db.refresh(membership)
    return membership


@router.get(
    "/{organization_id}/memberships",
    response_model=list[MembershipRead],
)
def list_members(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    require_membership(db, organization_id, user)

    return db.scalars(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id
        )
    ).all()
''')


# 7. Register API routers
write("main.py", '''
from fastapi import FastAPI

from fulfillflow.modules.organizations.router import (
    router as organizations_router,
)
from fulfillflow.modules.users.router import router as users_router

app = FastAPI(title="FulfillFlow API", version="0.1.0")


@app.get("/health")
def health_check():
    return {"status": "ok"}


app.include_router(users_router)
app.include_router(organizations_router)
''')


# 8. Add dependencies
path = Path("pyproject.toml")
content = path.read_text()

dependencies = [
    '"PyJWT>=2.9,<3",',
    '"email-validator>=2.2,<3",',
]

for dependency in dependencies:
    if dependency not in content:
        content = content.replace(
            '    "alembic>=1.14,<2",',
            '    "alembic>=1.14,<2",\\n    ' + dependency,
        )

path.write_text(content)
print("Updated:", path)


# 9. Confirm completion
print()
print("Authentication and membership API files generated.")
print("Next: install dependencies and create database migration.")
