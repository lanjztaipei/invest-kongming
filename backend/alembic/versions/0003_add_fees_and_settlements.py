"""Add fee schedule/tracking columns and settlement_records ledger table.

Revision ID: 0003_add_fees_and_settlements
Revises: 0002_add_stop_limit_slippage
Create Date: 2026-12-17 12:30:00+08:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_add_fees_and_settlements"
down_revision: str | Sequence[str] | None = "0002_add_stop_limit_slippage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRICE_NUMERIC = sa.Numeric(20, 2, asdecimal=True)
RATIO_NUMERIC = sa.Numeric(12, 6, asdecimal=True)
EXACT_DECIMAL = sa.Numeric(asdecimal=True)


def upgrade() -> None:
    # 1. holdings: realized_fees + fee schedule fields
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
            "fee_preset",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'zero'"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "fee_per_share",
            EXACT_DECIMAL,
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "fee_rate_pct",
            RATIO_NUMERIC,
            nullable=False,
            server_default=sa.text("0.000000"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "fee_min",
            PRICE_NUMERIC,
            nullable=False,
            server_default=sa.text("0.00"),
        ),
    )
    op.add_column(
        "holdings",
        sa.Column(
            "fee_max_pct",
            RATIO_NUMERIC,
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_holdings_realized_fees_non_negative",
        "holdings",
        "realized_fees >= 0",
    )
    op.create_check_constraint(
        "ck_holdings_fee_preset_valid",
        "holdings",
        "fee_preset IN ('zero', 'ibkr_tiered', 'ibkr_fixed', 'percentage', 'custom')",
    )
    op.create_check_constraint(
        "ck_holdings_fee_per_share_non_negative",
        "holdings",
        "fee_per_share >= 0",
    )
    op.create_check_constraint(
        "ck_holdings_fee_rate_pct_range",
        "holdings",
        "fee_rate_pct >= 0 AND fee_rate_pct < 1",
    )
    op.create_check_constraint(
        "ck_holdings_fee_min_non_negative",
        "holdings",
        "fee_min >= 0",
    )
    op.create_check_constraint(
        "ck_holdings_fee_max_pct_range",
        "holdings",
        "fee_max_pct IS NULL OR (fee_max_pct > 0 AND fee_max_pct <= 1)",
    )
    for col_name in (
        "realized_fees",
        "fee_preset",
        "fee_per_share",
        "fee_rate_pct",
        "fee_min",
    ):
        op.alter_column("holdings", col_name, server_default=None)

    # 2. holding_lots: buy_fee
    op.add_column(
        "holding_lots",
        sa.Column(
            "buy_fee",
            PRICE_NUMERIC,
            nullable=False,
            server_default=sa.text("0.00"),
        ),
    )
    op.create_check_constraint(
        "ck_holding_lots_buy_fee_non_negative",
        "holding_lots",
        "buy_fee >= 0",
    )
    op.alter_column("holding_lots", "buy_fee", server_default=None)

    # 3. orders: estimated_fee & actual_fee
    op.add_column(
        "orders",
        sa.Column("estimated_fee", PRICE_NUMERIC, nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("actual_fee", PRICE_NUMERIC, nullable=True),
    )
    op.create_check_constraint(
        "ck_orders_estimated_fee_non_negative",
        "orders",
        "estimated_fee IS NULL OR estimated_fee >= 0",
    )
    op.create_check_constraint(
        "ck_orders_actual_fee_non_negative",
        "orders",
        "actual_fee IS NULL OR actual_fee >= 0",
    )

    # 4. settlement_records: immutable per-settlement profit & fee ledger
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


def downgrade() -> None:
    op.drop_index("ix_settlement_records_session_settled", table_name="settlement_records")
    op.drop_index("ix_settlement_records_session_symbol_settled", table_name="settlement_records")
    op.drop_index("ix_settlement_records_holding_id", table_name="settlement_records")
    op.drop_index("ix_settlement_records_session_id", table_name="settlement_records")
    op.drop_table("settlement_records")

    op.drop_constraint("ck_orders_actual_fee_non_negative", "orders", type_="check")
    op.drop_constraint("ck_orders_estimated_fee_non_negative", "orders", type_="check")
    op.drop_column("orders", "actual_fee")
    op.drop_column("orders", "estimated_fee")

    op.drop_constraint("ck_holding_lots_buy_fee_non_negative", "holding_lots", type_="check")
    op.drop_column("holding_lots", "buy_fee")

    op.drop_constraint("ck_holdings_fee_max_pct_range", "holdings", type_="check")
    op.drop_constraint("ck_holdings_fee_min_non_negative", "holdings", type_="check")
    op.drop_constraint("ck_holdings_fee_rate_pct_range", "holdings", type_="check")
    op.drop_constraint("ck_holdings_fee_per_share_non_negative", "holdings", type_="check")
    op.drop_constraint("ck_holdings_fee_preset_valid", "holdings", type_="check")
    op.drop_constraint("ck_holdings_realized_fees_non_negative", "holdings", type_="check")
    op.drop_column("holdings", "fee_max_pct")
    op.drop_column("holdings", "fee_min")
    op.drop_column("holdings", "fee_rate_pct")
    op.drop_column("holdings", "fee_per_share")
    op.drop_column("holdings", "fee_preset")
    op.drop_column("holdings", "realized_fees")
