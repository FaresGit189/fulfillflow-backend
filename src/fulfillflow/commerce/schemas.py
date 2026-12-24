import uuid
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
