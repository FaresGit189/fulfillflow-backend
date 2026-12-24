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
