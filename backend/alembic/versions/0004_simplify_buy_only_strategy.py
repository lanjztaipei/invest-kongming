"""Simplify holdings to direct percentage parameters, remove settlements, and make orders buy-only.

Revision ID: 0004_simplify_buy_only_strategy
Revises: 0003_add_fees_and_settlements
Create Date: 2026-12-23 15:00:00+08:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_simplify_buy_only_strategy"
down_revision: str | Sequence[str] | None = "0003_add_fees_and_settlements"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRICE_NUMERIC = sa.Numeric(20, 2, asdecimal=True)
RATIO_NUMERIC = sa.Numeric(12, 6, asdecimal=True)
EXACT_DECIMAL = sa.Numeric(asdecimal=True)


def upgrade() -> None:
    # 1. Drop settlement_records table
    op.drop_index("ix_settlement_records_session_settled", table_name="settlement_records")
    op.drop_index("ix_settlement_records_session_symbol_settled", table_name="settlement_records")
    op.drop_index("ix_settlement_records_holding_id", table_name="settlement_records")
    op.drop_index("ix_settlement_records_session_id", table_name="settlement_records")
    op.drop_table("settlement_records")

    # 2. holdings: add direct percentage columns, drop ATR-mult / settlement / ATR columns
    op.add_column(
        "holdings",
        sa.Column(
            "grid_step_pct",
            RATIO_NUMERIC,
            nullable=False,
            server_default=sa.text("0.020000"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "trail_buffer_pct",
            RATIO_NUMERIC,
            nullable=False,
            server_default=sa.text("0.005000"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "stop_limit_slippage_pct",
            RATIO_NUMERIC,
            nullable=False,
            server_default=sa.text("0.002000"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "max_depth_pct",
            RATIO_NUMERIC,
            nullable=False,
            server_default=sa.text("0.200000"),
        ),
    )
    op.create_check_constraint(
        op.f("ck_holdings_grid_step_pct_range"),
        "holdings",
        "grid_step_pct > 0 AND grid_step_pct < 1",
    )
    op.create_check_constraint(
        op.f("ck_holdings_trail_buffer_pct_range"),
        "holdings",
        "trail_buffer_pct >= 0 AND trail_buffer_pct < 1",
    )
    op.create_check_constraint(
        op.f("ck_holdings_stop_limit_slippage_pct_range"),
        "holdings",
        "stop_limit_slippage_pct >= 0 AND stop_limit_slippage_pct < 1",
    )
    op.create_check_constraint(
        op.f("ck_holdings_max_depth_pct_range"),
        "holdings",
        "max_depth_pct > 0 AND max_depth_pct < 1",
    )
    for col_name in (
        "grid_step_pct",
        "trail_buffer_pct",
        "stop_limit_slippage_pct",
        "max_depth_pct",
    ):
        op.alter_column("holdings", col_name, server_default=None)

    op.drop_constraint(
        op.f("ck_holdings_realized_profit_non_negative"),
        "holdings",
        type_="check",
    )
    op.drop_constraint(
        "ck_holdings_realized_fees_non_negative",
        "holdings",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_holdings_base_profit_pool_non_negative"),
        "holdings",
        type_="check",
    )
    for col_name in (
        "grid_step_atr_mult",
        "trail_buffer_atr_mult",
        "stop_limit_slippage_atr_mult",
        "take_profit_atr_mult",
        "max_depth_atr_mult",
        "realized_profit",
        "realized_fees",
        "base_profit_pool",
        "atr_14_pct",
        "atr_50_pct",
        "atr_source",
        "atr_date",
    ):
        op.drop_column("holdings", col_name)

    # 3. orders: remove bracket/outside_rth/source_lot_id fields and tighten to BUY-only
    op.execute(
        sa.text(
            "DELETE FROM orders WHERE side <> 'BUY' "
            "OR order_type NOT IN ('LMT', 'STP_LMT') "
            "OR source_kind NOT IN ('initial_base', 'future_grid_buy')"
        )
    )
    op.drop_constraint(
        op.f("fk_orders_parent_order_id_orders"),
        "orders",
        type_="foreignkey",
    )
    op.drop_index(op.f("ix_orders_parent_order_id"), table_name="orders")
    op.drop_index(op.f("ix_orders_order_group_id"), table_name="orders")
    op.drop_column("orders", "order_group_id")
    op.drop_column("orders", "parent_order_id")
    op.drop_column("orders", "source_lot_id")
    op.drop_column("orders", "outside_rth")

    op.drop_constraint(op.f("ck_orders_order_side_valid"), "orders", type_="check")
    op.drop_constraint(op.f("ck_orders_order_type_valid"), "orders", type_="check")
    op.drop_constraint(op.f("ck_orders_order_source_kind_valid"), "orders", type_="check")
    op.create_check_constraint(
        op.f("ck_orders_order_side_valid"),
        "orders",
        "side IN ('BUY')",
    )
    op.create_check_constraint(
        op.f("ck_orders_order_type_valid"),
        "orders",
        "order_type IN ('LMT', 'STP_LMT')",
    )
    op.create_check_constraint(
        op.f("ck_orders_order_source_kind_valid"),
        "orders",
        "source_kind IN ('initial_base', 'future_grid_buy')",
    )


def downgrade() -> None:
    # 1. orders: restore bracket/outside_rth/source_lot_id fields and broader checks
    op.drop_constraint(op.f("ck_orders_order_source_kind_valid"), "orders", type_="check")
    op.drop_constraint(op.f("ck_orders_order_type_valid"), "orders", type_="check")
    op.drop_constraint(op.f("ck_orders_order_side_valid"), "orders", type_="check")
    op.create_check_constraint(
        op.f("ck_orders_order_side_valid"),
        "orders",
        "side IN ('BUY', 'SELL')",
    )
    op.create_check_constraint(
        op.f("ck_orders_order_type_valid"),
        "orders",
        "order_type IN ('LMT', 'STP_LMT', 'TRAIL', 'TRAIL_LMT')",
    )
    op.create_check_constraint(
        op.f("ck_orders_order_source_kind_valid"),
        "orders",
        "source_kind IN ('initial_base', 'future_grid_buy', 'holding_take_profit', 'reverse_buy', 'reverse_sell')",
    )

    op.add_column(
        "orders",
        sa.Column("outside_rth", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.alter_column("orders", "outside_rth", server_default=None)
    op.add_column("orders", sa.Column("source_lot_id", sa.String(length=36), nullable=True))
    op.add_column("orders", sa.Column("parent_order_id", sa.String(length=36), nullable=True))
    op.add_column("orders", sa.Column("order_group_id", sa.String(length=36), nullable=True))
    op.create_index(op.f("ix_orders_order_group_id"), "orders", ["order_group_id"], unique=False)
    op.create_index(op.f("ix_orders_parent_order_id"), "orders", ["parent_order_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_orders_parent_order_id_orders"),
        "orders",
        "orders",
        ["parent_order_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 2. holdings: restore ATR-mult, settlement, and ATR columns; drop direct pct columns
    op.add_column(
        "holdings",
        sa.Column(
            "grid_step_atr_mult",
            EXACT_DECIMAL,
            nullable=False,
            server_default=sa.text("0.6"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "trail_buffer_atr_mult",
            EXACT_DECIMAL,
            nullable=False,
            server_default=sa.text("0.15"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "stop_limit_slippage_atr_mult",
            EXACT_DECIMAL,
            nullable=False,
            server_default=sa.text("0.05"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "take_profit_atr_mult",
            EXACT_DECIMAL,
            nullable=False,
            server_default=sa.text("0.5"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "max_depth_atr_mult",
            EXACT_DECIMAL,
            nullable=False,
            server_default=sa.text("6"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "realized_profit",
            PRICE_NUMERIC,
            nullable=False,
            server_default=sa.text("0.00"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "realized_fees",
            PRICE_NUMERIC,
            nullable=False,
            server_default=sa.text("0.00"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "base_profit_pool",
            PRICE_NUMERIC,
            nullable=False,
            server_default=sa.text("0.00"),
        ),
    )
    op.add_column("holdings", sa.Column("atr_14_pct", RATIO_NUMERIC, nullable=True))
    op.add_column("holdings", sa.Column("atr_50_pct", RATIO_NUMERIC, nullable=True))
    op.add_column("holdings", sa.Column("atr_source", sa.String(length=16), nullable=True))
    op.add_column("holdings", sa.Column("atr_date", sa.String(length=10), nullable=True))

    op.create_check_constraint(
        op.f("ck_holdings_realized_profit_non_negative"),
        "holdings",
        "realized_profit >= 0",
    )
    op.create_check_constraint(
        "ck_holdings_realized_fees_non_negative",
        "holdings",
        "realized_fees >= 0",
    )
    op.create_check_constraint(
        op.f("ck_holdings_base_profit_pool_non_negative"),
        "holdings",
        "base_profit_pool >= 0",
    )
    for col_name in (
        "grid_step_atr_mult",
        "trail_buffer_atr_mult",
        "stop_limit_slippage_atr_mult",
        "take_profit_atr_mult",
        "max_depth_atr_mult",
        "realized_profit",
        "realized_fees",
        "base_profit_pool",
    ):
        op.alter_column("holdings", col_name, server_default=None)

    op.drop_constraint(op.f("ck_holdings_max_depth_pct_range"), "holdings", type_="check")
    op.drop_constraint(
        op.f("ck_holdings_stop_limit_slippage_pct_range"),
        "holdings",
        type_="check",
    )
    op.drop_constraint(op.f("ck_holdings_trail_buffer_pct_range"), "holdings", type_="check")
    op.drop_constraint(op.f("ck_holdings_grid_step_pct_range"), "holdings", type_="check")
    for col_name in (
        "max_depth_pct",
        "stop_limit_slippage_pct",
        "trail_buffer_pct",
        "grid_step_pct",
    ):
        op.drop_column("holdings", col_name)

    # 3. Recreate settlement_records table
    op.create_table(
        "settlement_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("holding_id", sa.String(length=36), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("source_lot_id", sa.String(length=36), nullable=True),
        sa.Column("entry_price", PRICE_NUMERIC, nullable=False),
        sa.Column("exit_price", PRICE_NUMERIC, nullable=False),
        sa.Column("shares", sa.Integer(), nullable=False),
        sa.Column("sell_shares", sa.Integer(), nullable=False),
        sa.Column("retain_shares", sa.Integer(), nullable=False),
        sa.Column("gross_gain", PRICE_NUMERIC, nullable=False),
        sa.Column("buy_fee", PRICE_NUMERIC, nullable=False),
        sa.Column("sell_fee", PRICE_NUMERIC, nullable=False),
        sa.Column("total_fee", PRICE_NUMERIC, nullable=False),
        sa.Column("net_gain", PRICE_NUMERIC, nullable=False),
        sa.Column("fee_drag_pct", RATIO_NUMERIC, nullable=True),
        sa.Column("filled_at", sa.String(length=32), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint("entry_price > 0", name="ck_settlement_records_entry_price_positive"),
        sa.CheckConstraint("exit_price > 0", name="ck_settlement_records_exit_price_positive"),
        sa.CheckConstraint("shares >= 1", name="ck_settlement_records_shares_positive"),
        sa.CheckConstraint(
            "sell_shares >= 0 AND retain_shares >= 0 AND sell_shares + retain_shares = shares",
            name="ck_settlement_records_share_split_valid",
        ),
        sa.CheckConstraint("buy_fee >= 0", name="ck_settlement_records_buy_fee_non_negative"),
        sa.CheckConstraint("sell_fee >= 0", name="ck_settlement_records_sell_fee_non_negative"),
        sa.CheckConstraint("total_fee >= 0", name="ck_settlement_records_total_fee_non_negative"),
        sa.ForeignKeyConstraint(
            ["holding_id"],
            ["holdings.id"],
            name="fk_settlement_records_holding_id_holdings",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_settlement_records"),
    )
    op.create_index("ix_settlement_records_session_id", "settlement_records", ["session_id"])
    op.create_index("ix_settlement_records_holding_id", "settlement_records", ["holding_id"])
    op.create_index(
        "ix_settlement_records_session_symbol_settled",
        "settlement_records",
        ["session_id", "symbol", "settled_at"],
    )
    op.create_index(
        "ix_settlement_records_session_settled",
        "settlement_records",
        ["session_id", "settled_at"],
    )
