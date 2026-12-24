"""Black-box API regression tests against the running Docker Compose stack.

Run: docker compose up -d && docker compose exec api alembic upgrade head
     python -m pytest -q tests/test_portfolio_api.py
The tests use unique accounts and organizations; no database reset is needed.
"""
import json
import os
import secrets
import urllib.error
import urllib.request
import uuid

import pytest

BASE = os.environ.get("FULFILLFLOW_TEST_URL", "http://localhost:8000").rstrip("/")


def api(method, path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw.decode(errors="replace")
        return error.code, payload


def expect(status, result, expected):
    assert status == expected, f"Expected {expected}, got {status}: {result}"
    return result


def create_identity():
    unique = uuid.uuid4().hex[:14]
    email = f"portfolio-{unique}@example.com"
    password = secrets.token_urlsafe(24)
    user = expect(*api("POST", "/users", {"email": email, "password": password}), 201)
    login = expect(*api("POST", "/users/login", {"email": email, "password": password}), 200)
    return user, login["access_token"]


def create_org(token):
    unique = uuid.uuid4().hex[:14]
    return expect(*api("POST", "/organizations", {"name": "Portfolio Test", "slug": f"portfolio-{unique}"}, token), 201)


def create_product(token, org_id, sku=None):
    sku = sku or f"SKU-{uuid.uuid4().hex[:14]}"
    return expect(*api("POST", f"/organizations/{org_id}/products", {"sku": sku, "name": "Sample", "price": "19.99"}, token), 201)


def inventory_path(org_id, product_id):
    return f"/organizations/{org_id}/products/{product_id}/inventory"


@pytest.fixture
def setup():
    user, token = create_identity()
    org = create_org(token)
    product = create_product(token, org["id"])
    return user, token, org["id"], product["id"]


def test_health():
    assert expect(*api("GET", "/health"), 200)["status"] == "ok"


def test_authentication_and_duplicate_email():
    unique = uuid.uuid4().hex[:14]
    credentials = {"email": f"portfolio-{unique}@example.com", "password": secrets.token_urlsafe(24)}
    expect(*api("POST", "/users", credentials), 201)
    expect(*api("POST", "/users", credentials), 409)
    expect(*api("POST", "/users/login", {**credentials, "password": "incorrect-password"}), 401)
    status, _ = api("GET", "/users/me")
    assert status in (401, 403)
    expect(*api("GET", "/users/me", token="invalid-token"), 401)


def test_duplicate_organization_slug():
    _, token = create_identity()
    org = create_org(token)
    expect(*api("POST", "/organizations", {"name": "Duplicate", "slug": org["slug"]}, token), 409)


def test_tenant_isolation_and_owner_membership():
    user_a, token_a = create_identity()
    user_b, token_b = create_identity()
    org_a = create_org(token_a)
    product_a = create_product(token_a, org_a["id"])
    org_id = org_a["id"]
    product_id = product_a["id"]
    expect(*api("GET", f"/organizations/{org_id}", token=token_b), 404)
    expect(*api("GET", f"/organizations/{org_id}/products", token=token_b), 404)
    expect(*api("GET", f"/organizations/{org_id}/products/{product_id}/inventory", token=token_b), 404)
    expect(*api("POST", f"/organizations/{org_id}/orders", {"items": [{"product_id": product_id, "quantity": 1}]}, token_b), 404)
    expect(*api("POST", f"/organizations/{org_id}/memberships", {"user_id": user_b["id"], "role": "member"}, token_b), 404)
    expect(*api("POST", f"/organizations/{org_id}/memberships", {"user_id": user_b["id"], "role": "member"}, token_a), 201)
    expect(*api("GET", f"/organizations/{org_id}/products", token=token_b), 200)
    expect(*api("POST", f"/organizations/{org_id}/memberships", {"user_id": user_a["id"], "role": "owner"}, token_b), 403)


def test_stock_validation_and_duplicate_sku(setup):
    _, token, org_id, product_id = setup
    product = expect(*api("GET", f"/organizations/{org_id}/products/{product_id}", token=token), 200)
    expect(*api("POST", f"/organizations/{org_id}/products", {"sku": product["sku"], "name": "Duplicate", "price": "1.00"}, token), 409)
    path = inventory_path(org_id, product_id)
    expect(*api("POST", path + "/adjust", {"delta": -1}, token), 409)
    expect(*api("POST", path + "/adjust", {"delta": 0}, token), 422)
    expect(*api("POST", path + "/adjust", {"delta": 10}, token), 200)
    expect(*api("POST", f"/organizations/{org_id}/orders", {"items": [{"product_id": product_id, "quantity": 11}]}, token), 409)
    stock = expect(*api("GET", path, token=token), 200)
    assert (stock["on_hand"], stock["reserved"], stock["available"]) == (10, 0, 10)


def test_reservation_fulfillment_and_double_fulfill(setup):
    _, token, org_id, product_id = setup
    path = inventory_path(org_id, product_id)
    expect(*api("POST", path + "/adjust", {"delta": 10}, token), 200)
    order = expect(*api("POST", f"/organizations/{org_id}/orders", {"items": [
        {"product_id": product_id, "quantity": 2}, {"product_id": product_id, "quantity": 3}
    ]}, token), 201)
    assert order["status"] == "pending"
    stock = expect(*api("GET", path, token=token), 200)
    assert (stock["on_hand"], stock["reserved"], stock["available"]) == (10, 5, 5)
    expect(*api("POST", path + "/adjust", {"delta": -6}, token), 409)
    order_path = f"/organizations/{org_id}/orders/{order['id']}"
    assert expect(*api("POST", order_path + "/fulfill", token=token), 200)["status"] == "fulfilled"
    expect(*api("POST", order_path + "/fulfill", token=token), 409)
    expect(*api("POST", order_path + "/cancel", token=token), 409)
    stock = expect(*api("GET", path, token=token), 200)
    assert (stock["on_hand"], stock["reserved"], stock["available"]) == (5, 0, 5)


def test_cancel_releases_reservation(setup):
    _, token, org_id, product_id = setup
    path = inventory_path(org_id, product_id)
    expect(*api("POST", path + "/adjust", {"delta": 7}, token), 200)
    order = expect(*api("POST", f"/organizations/{org_id}/orders", {"items": [{"product_id": product_id, "quantity": 4}]}, token), 201)
    order_path = f"/organizations/{org_id}/orders/{order['id']}"
    assert expect(*api("POST", order_path + "/cancel", token=token), 200)["status"] == "cancelled"
    expect(*api("POST", order_path + "/cancel", token=token), 409)
    expect(*api("POST", order_path + "/fulfill", token=token), 409)
    stock = expect(*api("GET", path, token=token), 200)
    assert (stock["on_hand"], stock["reserved"], stock["available"]) == (7, 0, 7)
