from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from app.models import OrderStatus

# Sends money as a number, not text
Money = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

# The biggest number a Postgres integer column can hold is 2,147,483,647
DbId = Annotated[int, Field(ge=1, le=2_147_483_647)]

class OrderCreate(BaseModel):
    restaurant_id: DbId
    delivery_lat: float = Field(ge=-90, le=90)
    delivery_lng: float = Field(ge=-180, le=180)
    total: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: OrderStatus
    total: Money
    restaurant_id: int
    rider_id: int | None
    created_at: datetime

class StatusUpdate(BaseModel):
    status : OrderStatus