"""One-time portfolio hardening and documentation batch for FulfillFlow.
Run from the repository root: python finish_fulfillflow.py
"""
from pathlib import Path

root = Path.cwd()
router = root / 'src/fulfillflow/modules/organizations/router.py'
if not router.exists() or not (root / 'pyproject.toml').exists():
    raise SystemExit('Run this script from the fulfillflow-backend repository root.')

source = router.read_text()
old = '''    db.add(organization)
    db.flush()

    db.add('''
new = '''    db.add(organization)

    db.add('''
if old in source:
    source = source.replace(old, new, 1)
    router.write_text(source)
    print('Fixed organization duplicate-slug error handling (flush now occurs during commit).')
elif '    db.add(organization)\n\n    db.add(' in source:
    print('Organization duplicate-slug fix already applied.')
else:
    raise SystemExit('Organization router differs from expected version; no further changes made.')

(root / 'tests').mkdir(exist_ok=True)
(root / 'tests/test_portfolio_api.py').write_text('''"""Black-box API regression tests against the running Docker Compose stack.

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
        with urllib.request.urlopen(request, timeout=30) as response:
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
''')
print('Created tests/test_portfolio_api.py (7 black-box regression tests).')

(root / 'README.md').write_text('''# FulfillFlow Backend

A **Python/FastAPI multi-tenant fulfillment API** built as a backend engineering portfolio project. It models organizations, user memberships, product catalogues, stock reservations and order fulfillment.

> **Scope:** Locally runnable demonstration backend. Not a hosted service or production-hardened commercial application.

## What it does

- Registers users and authenticates with bearer JWTs.
- Creates organizations and assigns the creator the `owner` role.
- Supports organization memberships with `owner` and `member` roles.
- Manages products with per-organization unique SKUs and decimal prices.
- Tracks on-hand, reserved and available inventory.
- Creates orders by reserving stock; fulfills orders by deducting stock, or cancels orders by releasing reservations.
- Prevents over-reservation using PostgreSQL row-level locks and database constraints.

## Architecture

```text
Client / Swagger UI
        |
        v
FastAPI HTTP routers  -- JWT authentication + organization membership checks
        |
        v
SQLAlchemy ORM / database sessions
        |
        v
PostgreSQL (users, organizations, memberships, products, inventory, orders, order_items)
```

The application uses a **modular monolith**: related features live in separate Python modules, but are deployed as one FastAPI process. Alembic tracks database schema changes. Docker Compose runs the API, PostgreSQL and a Redis service; **Redis is provisioned but not used by the demonstrated order workflow**.

## Repository navigation

| Path | Purpose |
| --- | --- |
| `src/fulfillflow/main.py` | FastAPI app, health check and router registration |
| `src/fulfillflow/auth/security.py` | Password hashing, JWT creation/validation and current-user dependency |
| `src/fulfillflow/modules/users/` | User model, registration, login and `/users/me` |
| `src/fulfillflow/modules/organizations/` | Organizations, memberships and authorization checks |
| `src/fulfillflow/commerce/models.py` | Product, inventory, order and order-item ORM models |
| `src/fulfillflow/commerce/schemas.py` | Pydantic request/response contracts |
| `src/fulfillflow/commerce/router.py` | Product, inventory and order endpoints; transactional stock logic |
| `src/fulfillflow/db/` | SQLAlchemy base and database session |
| `migrations/versions/` | Alembic database migrations |
| `tests/` | API regression and other tests |
| `Dockerfile`, `docker-compose.yml` | Local API/database/Redis containers |
| `build_mvp.py`, `build_business_modules.py` | Historical project code generators; **not needed for normal setup** |

Some directories are placeholders for future extensions; they do not represent implemented features.

## Requirements

- Docker with Docker Compose
- Python 3.12+ (for running the regression tests on your host)

## Run locally

```bash
# Clone the repository and enter its directory.
git clone https://github.com/FaresGit189/fulfillflow-backend.git
cd fulfillflow-backend

# Create a unique local signing secret (never commit this file).
python3 -c 'import secrets; from pathlib import Path; Path(".env").write_text("JWT_SECRET_KEY=" + secrets.token_urlsafe(48) + "\\n")'

# Build and start services.
docker compose up --build -d

# Apply database migrations.
docker compose exec api alembic upgrade head

# Check the API.
curl http://localhost:8000/health
```

Interactive API documentation: **http://localhost:8000/docs**. OpenAPI schema: **http://localhost:8000/openapi.json**.

The Compose database credentials are for **local development only**. Do not expose this configuration as a public production service.

To stop services without deleting database data: `docker compose down`. Do **not** add `-v` unless you intentionally want to delete the local PostgreSQL volume.

## API overview

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `POST` | `/users` | Register user |
| `POST` | `/users/login` | Log in and obtain JWT |
| `GET` | `/users/me` | Current user |
| `POST` | `/organizations` | Create organization |
| `GET` | `/organizations/{organization_id}` | Read organization |
| `POST` | `/organizations/{organization_id}/memberships` | Add member (owner only) |
| `GET` | `/organizations/{organization_id}/memberships` | List members |
| `POST` | `/organizations/{organization_id}/products` | Create product |
| `GET` | `/organizations/{organization_id}/products` | List products |
| `GET` | `/organizations/{organization_id}/products/{product_id}` | Read product |
| `GET` | `/organizations/{organization_id}/products/{product_id}/inventory` | Read stock |
| `POST` | `/organizations/{organization_id}/products/{product_id}/inventory/adjust` | Adjust stock |
| `POST` | `/organizations/{organization_id}/orders` | Create order and reserve stock |
| `GET` | `/organizations/{organization_id}/orders` | List orders |
| `GET` | `/organizations/{organization_id}/orders/{order_id}` | Read order |
| `POST` | `/organizations/{organization_id}/orders/{order_id}/fulfill` | Fulfill order |
| `POST` | `/organizations/{organization_id}/orders/{order_id}/cancel` | Cancel order |

Except registration, login and health, API routes require `Authorization: Bearer <token>`. Organization-specific routes also check membership.

## Business workflow

1. Register a user with `POST /users` (email and password of at least 12 characters).
2. Log in with `POST /users/login`; use the returned access token in Swagger's **Authorize** control.
3. Create an organization, then a product (SKU, name, price).
4. Increase the product's inventory using `{"delta": 100}`.
5. Create an order with `{"items": [{"product_id": "<UUID>", "quantity": 3}]}`.
6. Observe inventory: `on_hand=100`, `reserved=3`, `available=97`.
7. Fulfill the order: `on_hand=97`, `reserved=0`, `available=97`. Cancelling a pending order releases its reservation without reducing on-hand stock.

## Run regression tests

Start Docker and apply migrations first (see above). Then install development dependencies and run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q tests/test_portfolio_api.py
```

The black-box regression suite uses unique test accounts and organizations against the local API. It **writes test records to the development database**; do not run it against real customer data. Other pre-existing tests can be run separately with `python -m pytest -q` after their compatibility has been checked.

## Engineering decisions and limitations

- **Tenant isolation:** Membership is checked before organization-specific operations; queries also filter products and orders by organization ID.
- **Inventory consistency:** Order creation aggregates duplicate product IDs and locks affected inventory rows in deterministic order. Fulfillment and cancellation lock orders before changing stock.
- **Database integrity:** Foreign keys, uniqueness constraints and inventory checks provide a second line of defense.
- **Authentication:** PBKDF2-HMAC-SHA256 salted password hashes and HS256 JWTs with an eight-hour expiry. Secrets are supplied through environment variables.
- **Not implemented:** Public deployment, production secrets management, email verification, password reset, rate limiting, audit logs, monitoring, background job execution and performance benchmarking. These are deliberate portfolio scope boundaries, not claims of production readiness.

## License

No license has been selected. All rights remain with the repository owner unless a license is added.
''')
print('Created portfolio-focused README.md.')

ignore = root / '.gitignore'
current = ignore.read_text() if ignore.exists() else ''
for pattern in ('.env', '.venv/', '__pycache__/', '.pytest_cache/'):
    if pattern not in current.splitlines():
        current += '\n' + pattern
ignore.write_text(current)

accidental = root / 'migrations/versions/#'
if accidental.exists():
    accidental.unlink()
    print('Removed accidental migrations/versions/# file.')

print('\nReady. Run: python -m pytest -q tests/test_portfolio_api.py')
