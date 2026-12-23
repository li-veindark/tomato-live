"""Initial schema from docs/schema.dbml.

Revision ID: 0001
Revises:
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Postgres enum types, names and values exactly as in the schema.
# create_table creates each type the first time a column uses it.
role = sa.Enum("CUSTOMER", "RESTAURANT", "RIDER", "ADMIN", name="role")
order_status = sa.Enum(
    "PLACED", "ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED", name="order_status"
)
offer_status = sa.Enum("PENDING", "ACCEPTED", "EXPIRED", name="offer_status")
job_type = sa.Enum("DISPATCH", "OFFER_TIMEOUT", name="job_type")
job_status = sa.Enum("PENDING", "DONE", "FAILED", name="job_status")


def timestamps() -> list[sa.Column]:
    """created_at and updated_at: timestamptz, not null, default now()."""
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=True, unique=True),
        sa.Column("password_hash", sa.String(), nullable=True),
        sa.Column("user_role", role, nullable=False),
        *timestamps(),
    )

    op.create_table(
        "riders",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("capacity", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("is_online", sa.Boolean(), nullable=False, server_default=sa.false()),
        *timestamps(),
    )

    op.create_table(
        "restaurants",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("lat", sa.Double(), nullable=False),
        sa.Column("lng", sa.Double(), nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False, server_default=sa.true()),
        *timestamps(),
    )

    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("restaurant_id", sa.Integer(), sa.ForeignKey("restaurants.user_id"), nullable=False),
        sa.Column("rider_id", sa.Integer(), sa.ForeignKey("riders.user_id"), nullable=True),
        sa.Column("delivery_lat", sa.Double(), nullable=False),
        sa.Column("delivery_lng", sa.Double(), nullable=False),
        sa.Column("status", order_status, nullable=False, server_default="PLACED"),
        sa.Column("total", sa.Numeric(10, 2), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.UniqueConstraint(
            "customer_id", "idempotency_key", name="uq_orders_customer_id_idempotency_key"
        ),
    )

    op.create_table(
        "offers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("rider_id", sa.Integer(), sa.ForeignKey("riders.user_id"), nullable=False),
        sa.Column("status", offer_status, nullable=False, server_default="PENDING"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *timestamps(),
    )
    op.create_index(
    "one_pending_offer_per_order", "offers", ["order_id"],
    unique=True, postgresql_where=sa.text("status = 'PENDING'"),
)

    op.create_table(
        "payments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("event_id", sa.String(), nullable=False, unique=True),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        *timestamps(),
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("type", job_type, nullable=False),
        sa.Column("status", job_status, nullable=False, server_default="PENDING"),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        *timestamps(),
    )
    op.create_index("ix_jobs_status_run_at", "jobs", ["status", "run_at"])

    op.create_table(
        "order_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("event", sa.String(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        *timestamps(),
    )

    


def downgrade() -> None:
    # Children first, then parents, then the enum types.
    op.drop_index("ix_jobs_status_run_at", table_name="jobs")
    op.drop_index("one_pending_offer_per_order", table_name="offers") 
    for table in ("order_events", "jobs", "payments", "offers", "orders", "restaurants", "riders", "users"):
        op.drop_table(table)
    bind = op.get_bind()
    for enum_type in (job_status, job_type, offer_status, order_status, role):
        enum_type.drop(bind, checkfirst=True)
