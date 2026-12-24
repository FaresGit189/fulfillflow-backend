import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from fulfillflow.db.base import Base
from fulfillflow.db.session import get_db
from fulfillflow.main import app
from fulfillflow.modules.organizations.models import Organization


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    def override_get_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_create_organization(client):
    response = client.post(
        "/organizations",
        json={"name": "Test Company", "slug": "test-company"},
    )

    assert response.status_code == 201
    assert response.json()["name"] == "Test Company"
    assert response.json()["slug"] == "test-company"
    assert "id" in response.json()


def test_get_organization(client):
    created = client.post(
        "/organizations",
        json={"name": "Example", "slug": "example"},
    ).json()

    response = client.get(f"/organizations/{created['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_duplicate_slug(client):
    payload = {"name": "Example", "slug": "example"}

    first = client.post("/organizations", json=payload)
    second = client.post("/organizations", json=payload)

    assert first.status_code == 201
    assert second.status_code == 409


def test_organization_not_found(client):
    unknown_id = uuid.uuid4()

    response = client.get(f"/organizations/{unknown_id}")

    assert response.status_code == 404
