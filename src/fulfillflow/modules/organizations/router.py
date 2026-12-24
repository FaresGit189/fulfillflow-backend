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

    try:
        db.add(organization)
        db.flush()

        db.add(
            OrganizationMembership(
                organization_id=organization.id,
                user_id=user.id,
                role="owner",
            )
        )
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
