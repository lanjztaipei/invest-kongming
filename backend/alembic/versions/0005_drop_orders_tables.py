"""Drop orders and order_submissions tables after removing mock broker queue.

Revision ID: 0005_drop_orders_tables
Revises: 0004_simplify_buy_only_strategy
Create Date: 2026-12-23 16:40:00+08:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_drop_orders_tables"
down_revision: str | Sequence[str] | None = "0004_simplify_buy_only_strategy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRICE_NUMERIC = sa.Numeric(20, 2, asdecimal=True)
RATIO_NUMERIC = sa.Numeric(12, 6, asdecimal=True)


def upgrade() -> None:
    op.drop_table("order_submissions")

    op.drop_index(
        "ix_orders_session_idempotency_key",
        table_name="orders",
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.drop_index("ix_orders_session_symbol_status", table_name="orders")
    op.drop_index(op.f("ix_orders_session_id"), table_name="orders")
    op.drop_index(op.f("ix_orders_broker_order_id"), table_name="orders")
    op.drop_table("orders")


def downgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("broker_name", sa.String(length=32), nullable=False),
        sa.Column("broker_order_id", sa.String(length=64), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("order_type", sa.String(length=16), nullable=False),
        sa.Column("source_kind", sa.String(length=32), nullable=False),
        sa.Column("grid_level", sa.Integer(), nullable=True),
        sa.Column("shares", sa.Integer(), nullable=False),
        sa.Column("trigger_price", PRICE_NUMERIC, nullable=True),
        sa.Column("stop_price", PRICE_NUMERIC, nullable=True),
        sa.Column("limit_price", PRICE_NUMERIC, nullable=True),
        sa.Column("trail_pct", RATIO_NUMERIC, nullable=True),
        sa.Column("estimated_notional", PRICE_NUMERIC, nullable=True),
        sa.Column("estimated_fee", PRICE_NUMERIC, nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("filled_price", PRICE_NUMERIC, nullable=True),
        sa.Column("filled_shares", sa.Integer(), nullable=True),
        sa.Column("actual_fee", PRICE_NUMERIC, nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("side IN ('BUY')", name=op.f("ck_orders_order_side_valid")),
        sa.CheckConstraint(
            "order_type IN ('LMT', 'STP_LMT')",
            name=op.f("ck_orders_order_type_valid"),
        ),
        sa.CheckConstraint(
            "source_kind IN ('initial_base', 'future_grid_buy')",
            name=op.f("ck_orders_order_source_kind_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_review', 'submitted', 'filled', 'cancelled', 'rejected')",
            name=op.f("ck_orders_order_status_valid"),
        ),
        sa.CheckConstraint("shares >= 1", name=op.f("ck_orders_order_shares_positive")),
        sa.CheckConstraint(
            "estimated_fee IS NULL OR estimated_fee >= 0",
            name="ck_orders_estimated_fee_non_negative",
        ),
        sa.CheckConstraint(
            "actual_fee IS NULL OR actual_fee >= 0",
            name="ck_orders_actual_fee_non_negative",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
    )
    op.create_index(op.f("ix_orders_broker_order_id"), "orders", ["broker_order_id"], unique=False)
    op.create_index(op.f("ix_orders_session_id"), "orders", ["session_id"], unique=False)
    op.create_index(
        "ix_orders_session_symbol_status",
        "orders",
        ["session_id", "symbol", "status"],
        unique=False,
    )
    op.create_index(
        "ix_orders_session_idempotency_key",
        "orders",
        ["session_id", "idempotency_key"],
        unique=False,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "order_submissions",
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint(
            "session_id",
            "idempotency_key",
            name=op.f("pk_order_submissions"),
        ),
    )
