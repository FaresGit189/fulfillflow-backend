# FulfillFlow Backend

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
python3 -c 'import secrets; from pathlib import Path; Path(".env").write_text("JWT_SECRET_KEY=" + secrets.token_urlsafe(48) + "\n")'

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
