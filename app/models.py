"""SQLAlchemy models, matching docs/schema.dbml one-to-one.

Money (orders.total, payments.amount) is Numeric(10, 2) in rupees, read as
Decimal. Never convert it to float: exact comparisons would break.
All times are timestamptz (DateTime(timezone=True)).
Defaults are server-side (Postgres fills them), exactly as in the schema.

Note: updated_at defaults to now() on insert only. Postgres does not change
it on UPDATE by itself; set it when you update a row (or add a trigger).
"""

import enum
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


# ---------------------------------------------------------------- enums


class Role(enum.Enum):
    CUSTOMER = "CUSTOMER"
    RESTAURANT = "RESTAURANT"
    RIDER = "RIDER"
    ADMIN = "ADMIN"


class OrderStatus(enum.Enum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    READY = "READY"
    PICKED_UP = "PICKED_UP"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class OfferStatus(enum.Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    EXPIRED = "EXPIRED"


class JobType(enum.Enum):
    DISPATCH = "DISPATCH"
    OFFER_TIMEOUT = "OFFER_TIMEOUT"


class JobStatus(enum.Enum):
    PENDING = "PENDING"
    DONE = "DONE"
    FAILED = "FAILED"


# Postgres enum types, named as in the schema.
role = Enum(Role, name="role")
order_status = Enum(OrderStatus, name="order_status")
offer_status = Enum(OfferStatus, name="offer_status")
job_type = Enum(JobType, name="job_type")
job_status = Enum(JobStatus, name="job_status")


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _updated_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


# ---------------------------------------------------------------- tables


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str | None] = mapped_column(String, unique=True)  # empty for test users
    password_hash: Mapped[str | None] = mapped_column(String)  # empty for test users
    user_role: Mapped[Role] = mapped_column(role, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Rider(Base):
    __tablename__ = "riders"

    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), primary_key=True)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2")
    is_online: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Restaurant(Base):
    __tablename__ = "restaurants"

    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), primary_key=True)
    lat: Mapped[float] = mapped_column(Double, nullable=False)
    lng: Mapped[float] = mapped_column(Double, nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint(
            "customer_id", "idempotency_key", name="uq_orders_customer_id_idempotency_key"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    restaurant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("restaurants.user_id"), nullable=False
    )
    rider_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("riders.user_id")
    )  # empty until a rider accepts
    delivery_lat: Mapped[float] = mapped_column(Double, nullable=False)
    delivery_lng: Mapped[float] = mapped_column(Double, nullable=False)
    status: Mapped[OrderStatus] = mapped_column(
        order_status, nullable=False, server_default=OrderStatus.PLACED.value
    )
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)  # rupees
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # empty until payment succeeds
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Offer(Base):
    __tablename__ = "offers"

    __table_args__ = (Index("one_pending_offer_per_order", "order_id", unique=True, postgresql_where=text("status = 'PENDING'"),
                        ),
                    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(Integer, ForeignKey("orders.id"), nullable=False)
    rider_id: Mapped[int] = mapped_column(Integer, ForeignKey("riders.user_id"), nullable=False)
    status: Mapped[OfferStatus] = mapped_column(
        offer_status, nullable=False, server_default=OfferStatus.PENDING.value
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(Integer, ForeignKey("orders.id"), nullable=False)
    event_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    type: Mapped[str] = mapped_column(String, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)  # rupees
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_run_at", "status", "run_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(Integer, ForeignKey("orders.id"), nullable=False)
    type: Mapped[JobType] = mapped_column(job_type, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        job_status, nullable=False, server_default=JobStatus.PENDING.value
    )
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class OrderEvent(Base):
    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(Integer, ForeignKey("orders.id"), nullable=False)
    event: Mapped[str] = mapped_column(String, nullable=False)
    details: Mapped[Any | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
