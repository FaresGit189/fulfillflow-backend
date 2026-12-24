import uuid

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fulfillflow.db.base import Base
from fulfillflow.modules.organizations.models import Organization
from fulfillflow.modules.organizations.membership_models import OrganizationMembership
from fulfillflow.modules.users.models import User


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)

    with Session(engine) as db:
        yield db

    engine.dispose()


def test_user_can_join_multiple_organizations(session):
    user = User(email="alice@example.com", password_hash="test-only-hash")
    org1 = Organization(name="Company One", slug="company-one")
    org2 = Organization(name="Company Two", slug="company-two")
    session.add_all([user, org1, org2])
    session.flush()

    session.add_all([
        OrganizationMembership(user_id=user.id, organization_id=org1.id, role="owner"),
        OrganizationMembership(user_id=user.id, organization_id=org2.id, role="member"),
    ])
    session.commit()

    assert session.query(OrganizationMembership).count() == 2


def test_duplicate_membership_rejected(session):
    user = User(email="bob@example.com", password_hash="test-only-hash")
    org = Organization(name="Company", slug="company")
    session.add_all([user, org])
    session.flush()

    session.add(OrganizationMembership(user_id=user.id, organization_id=org.id))
    session.commit()

    session.add(OrganizationMembership(user_id=user.id, organization_id=org.id))

    with pytest.raises(IntegrityError):
        session.commit()


def test_membership_requires_existing_user_and_organization(session):
    session.add(
        OrganizationMembership(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()
