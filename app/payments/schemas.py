from decimal import Decimal

from pydantic import BaseModel, Field

from app.orders.schemas import DbId


class PaymentData(BaseModel):
    order_id: DbId
    amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class PaymentEvent(BaseModel):
    id: str = Field(min_length=1, max_length=255, pattern=r"^[^\x00]+$")
    type: str = Field(min_length=1, max_length=255, pattern=r"^[^\x00]+$")
    data: PaymentData
