"""Generate FulfillFlow MVP products, inventory, orders and fulfillment modules.
Run once from the repository root: python build_business_modules.py
"""
from pathlib import Path

ROOT = Path('src/fulfillflow')
if not (ROOT / 'main.py').exists():
    raise SystemExit('Run from the fulfillflow-backend repository root.')

files = {
'commerce/__init__.py': '',
'commerce/models.py': '''import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from fulfillflow.db.base import Base


def utcnow():
    return datetime.now(timezone.utc)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("organization_id", "sku", name="uq_product_org_sku"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class Inventory(Base):
    __tablename__ = "inventory"
    __table_args__ = (
        UniqueConstraint("product_id", name="uq_inventory_product"),
        CheckConstraint("on_hand >= 0", name="ck_inventory_on_hand_nonnegative"),
        CheckConstraint("reserved >= 0 AND reserved <= on_hand", name="ck_inventory_reserved_valid"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_order_item_positive_quantity"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), nullable=False, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
''',
'commerce/schemas.py': '''import uuid
from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field


class ProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class ProductRead(ProductCreate):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID


class InventoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    product_id: uuid.UUID
    on_hand: int
    reserved: int
    available: int


class InventoryAdjustment(BaseModel):
    delta: int = Field(ne=0)


class OrderItemCreate(BaseModel):
    product_id: uuid.UUID
    quantity: int = Field(gt=0)


class OrderCreate(BaseModel):
    items: list[OrderItemCreate] = Field(min_length=1)


class OrderItemRead(BaseModel):
    product_id: uuid.UUID
    quantity: int
    unit_price: Decimal


class OrderRead(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    status: str
    created_at: datetime
    items: list[OrderItemRead]
''',
'commerce/router.py': '''import uuid
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fulfillflow.auth.security import current_user
from fulfillflow.db.session import get_db
from fulfillflow.modules.organizations.router import require_membership
from fulfillflow.modules.users.models import User
from fulfillflow.commerce.models import Inventory, Order, OrderItem, Product
from fulfillflow.commerce.schemas import (
    InventoryAdjustment, InventoryRead, OrderCreate, OrderItemRead,
    OrderRead, ProductCreate, ProductRead,
)

router = APIRouter(prefix="/organizations/{organization_id}", tags=["commerce"])


def inventory_read(stock: Inventory) -> InventoryRead:
    return InventoryRead(product_id=stock.product_id, on_hand=stock.on_hand,
                         reserved=stock.reserved, available=stock.on_hand-stock.reserved)


def get_product(db, organization_id, product_id):
    product = db.scalar(select(Product).where(Product.id == product_id, Product.organization_id == organization_id))
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def get_order(db, organization_id, order_id, lock=False):
    stmt = select(Order).where(Order.id == order_id, Order.organization_id == organization_id)
    if lock:
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


def order_read(db, order):
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id)).all()
    return OrderRead(id=order.id, organization_id=order.organization_id, status=order.status,
                     created_at=order.created_at,
                     items=[OrderItemRead(product_id=i.product_id, quantity=i.quantity, unit_price=i.unit_price) for i in items])


@router.post("/products", response_model=ProductRead, status_code=201)
def create_product(organization_id: uuid.UUID, payload: ProductCreate,
                   db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    product = Product(organization_id=organization_id, **payload.model_dump())
    db.add(product)
    try:
        db.flush()
        db.add(Inventory(organization_id=organization_id, product_id=product.id, on_hand=0, reserved=0))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="SKU already exists")
    db.refresh(product)
    return product


@router.get("/products", response_model=list[ProductRead])
def list_products(organization_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    return db.scalars(select(Product).where(Product.organization_id == organization_id).order_by(Product.sku)).all()


@router.get("/products/{product_id}", response_model=ProductRead)
def read_product(organization_id: uuid.UUID, product_id: uuid.UUID,
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    return get_product(db, organization_id, product_id)


@router.get("/products/{product_id}/inventory", response_model=InventoryRead)
def read_inventory(organization_id: uuid.UUID, product_id: uuid.UUID,
                   db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    get_product(db, organization_id, product_id)
    stock = db.scalar(select(Inventory).where(Inventory.product_id == product_id,
                                              Inventory.organization_id == organization_id))
    if stock is None:
        raise HTTPException(status_code=404, detail="Inventory not found")
    return inventory_read(stock)


@router.post("/products/{product_id}/inventory/adjust", response_model=InventoryRead)
def adjust_inventory(organization_id: uuid.UUID, product_id: uuid.UUID, payload: InventoryAdjustment,
                     db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    get_product(db, organization_id, product_id)
    stock = db.scalar(select(Inventory).where(Inventory.product_id == product_id,
                       Inventory.organization_id == organization_id).with_for_update())
    if stock is None:
        raise HTTPException(status_code=404, detail="Inventory not found")
    if stock.on_hand + payload.delta < stock.reserved:
        raise HTTPException(status_code=409, detail="Adjustment would reduce stock below reserved quantity")
    stock.on_hand += payload.delta
    db.commit()
    return inventory_read(stock)


@router.post("/orders", response_model=OrderRead, status_code=201)
def create_order(organization_id: uuid.UUID, payload: OrderCreate,
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    quantities = Counter()
    for item in payload.items:
        quantities[item.product_id] += item.quantity
    product_ids = sorted(quantities, key=str)
    # Lock all affected inventory rows in deterministic order to avoid deadlocks.
    stocks = {}
    prices = {}
    for product_id in product_ids:
        product = get_product(db, organization_id, product_id)
        stock = db.scalar(select(Inventory).where(Inventory.product_id == product_id,
                          Inventory.organization_id == organization_id).with_for_update())
        if stock is None or stock.on_hand - stock.reserved < quantities[product_id]:
            raise HTTPException(status_code=409, detail=f"Insufficient stock for product {product_id}")
        stocks[product_id] = stock
        prices[product_id] = product.price
    order = Order(organization_id=organization_id, status="pending")
    db.add(order)
    db.flush()
    for product_id in product_ids:
        stocks[product_id].reserved += quantities[product_id]
        db.add(OrderItem(order_id=order.id, product_id=product_id,
                         quantity=quantities[product_id], unit_price=prices[product_id]))
    db.commit()
    return order_read(db, order)


@router.get("/orders", response_model=list[OrderRead])
def list_orders(organization_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    orders = db.scalars(select(Order).where(Order.organization_id == organization_id)
                        .order_by(Order.created_at.desc())).all()
    return [order_read(db, order) for order in orders]


@router.get("/orders/{order_id}", response_model=OrderRead)
def read_order(organization_id: uuid.UUID, order_id: uuid.UUID,
               db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    return order_read(db, get_order(db, organization_id, order_id))


@router.post("/orders/{order_id}/fulfill", response_model=OrderRead)
def fulfill_order(organization_id: uuid.UUID, order_id: uuid.UUID,
                  db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    order = get_order(db, organization_id, order_id, lock=True)
    if order.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending orders can be fulfilled")
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)
                       .order_by(OrderItem.product_id)).all()
    for item in items:
        stock = db.scalar(select(Inventory).where(Inventory.product_id == item.product_id,
                          Inventory.organization_id == organization_id).with_for_update())
        if stock is None or stock.reserved < item.quantity or stock.on_hand < item.quantity:
            raise HTTPException(status_code=409, detail="Inventory reservation is inconsistent")
        stock.reserved -= item.quantity
        stock.on_hand -= item.quantity
    order.status = "fulfilled"
    db.commit()
    return order_read(db, order)


@router.post("/orders/{order_id}/cancel", response_model=OrderRead)
def cancel_order(organization_id: uuid.UUID, order_id: uuid.UUID,
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_membership(db, organization_id, user)
    order = get_order(db, organization_id, order_id, lock=True)
    if order.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending orders can be cancelled")
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)
                       .order_by(OrderItem.product_id)).all()
    for item in items:
        stock = db.scalar(select(Inventory).where(Inventory.product_id == item.product_id,
                          Inventory.organization_id == organization_id).with_for_update())
        if stock is None or stock.reserved < item.quantity:
            raise HTTPException(status_code=409, detail="Inventory reservation is inconsistent")
        stock.reserved -= item.quantity
    order.status = "cancelled"
    db.commit()
    return order_read(db, order)
''',
}

for relative, content in files.items():
    path = ROOT / relative
    if path.exists():
        raise SystemExit(f'Refusing to overwrite existing file: {path}')

main = ROOT / 'main.py'
main_text = main.read_text()
if 'commerce.router' not in main_text:
    main_text += '\nfrom fulfillflow.commerce.router import router as commerce_router\napp.include_router(commerce_router)\n'
    main.write_text(main_text)

env = Path('migrations/env.py')
env_text = env.read_text()
if 'fulfillflow.commerce.models' not in env_text:
    env_text = 'from fulfillflow.commerce.models import Product, Inventory, Order, OrderItem\n' + env_text
    env.write_text(env_text)

for relative, content in files.items():
    path = ROOT / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    print('Created:', path)
print('Updated:', main)
print('Updated:', env)
print('Business modules generated. Next: rebuild and autogenerate migration.')
