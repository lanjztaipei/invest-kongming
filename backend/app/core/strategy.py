"""Pure VAG Grid strategy engine and settlement math (no I/O, no FastAPI)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from app.core.decimal_utils import (
    ONE,
    ZERO,
    decimal_context,
    floor_int,
    round_price,
    round_ratio,
    round_trail_pct,
)
from app.core.errors import ValidationError
from app.core.fees import (
    FeeSchedule,
    compute_fee_drag_pct,
    estimate_order_fee,
    is_high_fee_drag,
    validate_fee_amount,
    validate_fee_schedule,
)

SYMBOL_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,10}$")

HALF = Decimal("0.5")
MAX_GRID_LEVELS = 100

WARNING_MESSAGES: dict[str, str] = {
    "NO_POSITION": "目前無持股部位（底倉股數為 0），無法計算未來加碼網格。",
    "BUDGET_EXHAUSTED": "目前已投入資金已達或超過有效總預算，無法產生未來加碼網格。",
    "GRID_FULL": "已成交網格層數已達上限，無剩餘可掛單網格層數。",
    "HIGH_FEE_DRAG": "部分網格預估手續費侵蝕率超過 15% 或導致負淨利，建議調整單層預算、費率方案或停利間距。",
}


@dataclass(frozen=True)
class WarningItem:
    code: str
    message: str


@dataclass(frozen=True)
class HoldingLotInput:
    type: Literal["base", "grid"]
    price: Decimal
    shares: int
    id: str | None = None
    filled_at: str | None = None
    note: str | None = None
    buy_fee: Decimal = ZERO


@dataclass(frozen=True)
class StrategyInput:
    symbol: str
    budget: Decimal
    initial_price: Decimal
    atr_14_pct: Decimal
    atr_50_pct: Decimal
    base_ratio: Decimal = Decimal("0.30")
    grid_step_atr_mult: Decimal = Decimal("0.6")
    trail_buffer_atr_mult: Decimal = Decimal("0.15")
    stop_limit_slippage_atr_mult: Decimal = Decimal("0.05")
    take_profit_atr_mult: Decimal = Decimal("0.5")
    max_depth_atr_mult: Decimal = Decimal("6")
    realized_profit: Decimal = ZERO
    realized_fees: Decimal = ZERO
    base_profit_pool: Decimal = ZERO
    fee_schedule: FeeSchedule = field(default_factory=FeeSchedule)
    holdings: tuple[HoldingLotInput, ...] = field(default_factory=tuple)
    current_price: Decimal | None = None


@dataclass(frozen=True)
class ReverseBuyOrder:
    buy_trigger_price: Decimal
    buy_trail_pct: Decimal
    buy_max_price: Decimal
    buy_stop_limit_price: Decimal
    shares: int


@dataclass(frozen=True)
class ComputedLot:
    id: str | None
    type: Literal["base", "grid"]
    price: Decimal
    shares: int
    filled_at: str | None
    note: str | None
    take_profit_price: Decimal | None
    take_profit_trail_pct: Decimal | None
    take_profit_reached: bool | None
    expected_profit: Decimal | None
    projected_base_pool: Decimal | None
    retain_shares: int
    sell_shares: int
    reverse_buy: ReverseBuyOrder | None
    buy_fee: Decimal = ZERO
    estimated_sell_fee: Decimal | None = None
    expected_net_profit: Decimal | None = None
    fee_drag_pct: Decimal | None = None


@dataclass(frozen=True)
class ReverseSellOrder:
    sell_trigger_price: Decimal
    sell_trail_pct: Decimal
    expected_profit: Decimal
    projected_base_pool: Decimal
    retain_shares: int
    sell_shares: int
    estimated_sell_fee: Decimal = ZERO
    expected_net_profit: Decimal = ZERO
    fee_drag_pct: Decimal | None = None


@dataclass(frozen=True)
class FutureGridLevel:
    level: int
    buy_trigger_price: Decimal
    buy_trail_pct: Decimal
    buy_max_price: Decimal
    buy_stop_limit_price: Decimal
    buy_shares: int
    cumulative_investment: Decimal
    take_profit_price: Decimal
    breached: bool | None
    reverse_sell: ReverseSellOrder
    estimated_buy_fee: Decimal = ZERO


@dataclass(frozen=True)
class StrategyParamsSummary:
    effective_atr_pct: Decimal
    grid_step_pct: Decimal
    trail_buffer_pct: Decimal
    stop_limit_slippage_pct: Decimal
    take_profit_pct: Decimal
    total_grid_levels: int
    remaining_grid_levels: int
    max_safe_drop_pct: Decimal


@dataclass(frozen=True)
class StrategyDashboard:
    total_shares: int
    base_shares: int
    grid_shares: int
    average_cost: Decimal | None
    budget: Decimal
    realized_profit: Decimal
    effective_budget: Decimal
    base_profit_pool: Decimal
    invested_capital: Decimal
    remaining_cash: Decimal
    utilization_pct: Decimal
    remaining_coverage_pct: Decimal
    anchor_price: Decimal | None
    warnings: tuple[WarningItem, ...]
    realized_fees: Decimal = ZERO
    open_buy_fees: Decimal = ZERO
    total_fees_paid: Decimal = ZERO
    net_realized_profit: Decimal = ZERO
    realized_fee_drag_pct: Decimal | None = None


@dataclass(frozen=True)
class StrategyResult:
    symbol: str
    mode: Literal["new", "rebalance"]
    initial_base_shares: int | None
    filled_grid_count: int
    capital_growth_rate: Decimal | None
    params_summary: StrategyParamsSummary
    dashboard: StrategyDashboard
    holdings: tuple[ComputedLot, ...]
    future_grid: tuple[FutureGridLevel, ...]
    fee_schedule: FeeSchedule = field(default_factory=FeeSchedule)


@dataclass(frozen=True)
class SettlementCalculation:
    realized_gain: Decimal
    retain_shares: int
    sell_shares: int
    new_realized_profit: Decimal
    new_base_profit_pool: Decimal
    new_base_shares: int | None
    new_base_price: Decimal | None
    gross_gain: Decimal = ZERO
    buy_fee: Decimal = ZERO
    sell_fee: Decimal = ZERO
    total_fee: Decimal = ZERO
    net_gain: Decimal = ZERO
    fee_drag_pct: Decimal | None = None
    new_realized_fees: Decimal = ZERO


def validate_symbol(symbol: str) -> str:
    """Normalize symbol to uppercase and validate against ^[A-Z0-9.\\-]{1,10}$."""
    if not isinstance(symbol, str):
        raise ValidationError("symbol 必須為字串")
    normalized = symbol.upper()
    if not SYMBOL_PATTERN.fullmatch(normalized):
        raise ValidationError("symbol 格式不合法，須符合 ^[A-Z0-9.\\-]{1,10}$")
    return normalized


def _ensure_finite(value: Decimal, name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValidationError(f"{name} 必須為有限數值")


def validate_core_params(
    *,
    budget: Decimal,
    initial_price: Decimal,
    base_ratio: Decimal,
    grid_step_atr_mult: Decimal,
    trail_buffer_atr_mult: Decimal,
    stop_limit_slippage_atr_mult: Decimal = Decimal("0.05"),
    take_profit_atr_mult: Decimal,
    max_depth_atr_mult: Decimal,
    realized_profit: Decimal,
    base_profit_pool: Decimal,
    realized_fees: Decimal = ZERO,
) -> int:
    """Validate strategy parameters (excluding ATR) and return total_grid_levels."""
    for value, name in (
        (budget, "budget"),
        (initial_price, "initial_price"),
        (base_ratio, "base_ratio"),
        (grid_step_atr_mult, "grid_step_atr_mult"),
        (trail_buffer_atr_mult, "trail_buffer_atr_mult"),
        (stop_limit_slippage_atr_mult, "stop_limit_slippage_atr_mult"),
        (take_profit_atr_mult, "take_profit_atr_mult"),
        (max_depth_atr_mult, "max_depth_atr_mult"),
        (realized_profit, "realized_profit"),
        (realized_fees, "realized_fees"),
        (base_profit_pool, "base_profit_pool"),
    ):
        _ensure_finite(value, name)

    if budget <= ZERO:
        raise ValidationError("budget 必須大於 0")
    if initial_price <= ZERO:
        raise ValidationError("initial_price 必須大於 0")
    if base_ratio <= ZERO or base_ratio > ONE:
        raise ValidationError("base_ratio 必須介於 (0, 1]")
    if grid_step_atr_mult <= ZERO:
        raise ValidationError("grid_step_atr_mult 必須大於 0")
    if trail_buffer_atr_mult < ZERO:
        raise ValidationError("trail_buffer_atr_mult 必須大於或等於 0")
    if stop_limit_slippage_atr_mult < ZERO:
        raise ValidationError("stop_limit_slippage_atr_mult 必須大於或等於 0")
    if take_profit_atr_mult <= ZERO:
        raise ValidationError("take_profit_atr_mult 必須大於 0")
    if max_depth_atr_mult <= ZERO:
        raise ValidationError("max_depth_atr_mult 必須大於 0")
    if realized_profit < ZERO:
        raise ValidationError("realized_profit 必須大於或等於 0")
    if realized_fees < ZERO:
        raise ValidationError("realized_fees 必須大於或等於 0")
    if base_profit_pool < ZERO:
        raise ValidationError("base_profit_pool 必須大於或等於 0")

    with decimal_context():
        raw_grid_levels = floor_int(max_depth_atr_mult / grid_step_atr_mult)
    if raw_grid_levels > MAX_GRID_LEVELS:
        raise ValidationError(
            f"⌊max_depth_atr_mult / grid_step_atr_mult⌋ = {raw_grid_levels} 不可超過 {MAX_GRID_LEVELS}"
        )
    return max(1, raw_grid_levels)


def validate_atr_params(
    *,
    atr_14_pct: Decimal,
    atr_50_pct: Decimal,
    grid_step_atr_mult: Decimal,
) -> tuple[Decimal, Decimal]:
    """Validate ATR percentages and grid_step_pct = grid_step_atr_mult * max(atr_50_pct, atr_14_pct) < 1."""
    _ensure_finite(atr_14_pct, "atr_14_pct")
    _ensure_finite(atr_50_pct, "atr_50_pct")
    _ensure_finite(grid_step_atr_mult, "grid_step_atr_mult")

    if atr_14_pct <= ZERO or atr_14_pct >= ONE:
        raise ValidationError("atr_14_pct 必須介於 (0, 1)")
    if atr_50_pct <= ZERO or atr_50_pct >= ONE:
        raise ValidationError("atr_50_pct 必須介於 (0, 1)")

    with decimal_context():
        effective_atr_pct = max(atr_50_pct, atr_14_pct)
        grid_step_pct = grid_step_atr_mult * effective_atr_pct
    if grid_step_pct >= ONE:
        raise ValidationError(
            "單層網格間距 grid_step_pct = grid_step_atr_mult × effective_atr_pct 必須小於 1"
        )
    return effective_atr_pct, grid_step_pct


def validate_lot_fields(
    lot_type: str,
    price: Decimal,
    shares: int,
    *,
    buy_fee: Decimal = ZERO,
) -> None:
    """Validate a single holding lot."""
    if lot_type not in ("base", "grid"):
        raise ValidationError("lot.type 只能為 'base' 或 'grid'")
    _ensure_finite(price, "lot.price")
    if price <= ZERO:
        raise ValidationError("lot.price 必須大於 0")
    if isinstance(shares, bool) or not isinstance(shares, int) or shares < 1:
        raise ValidationError("lot.shares 必須為 >= 1 的整數")
    validate_fee_amount(buy_fee, "lot.buy_fee")


def validate_holdings_list(holdings: Sequence[HoldingLotInput]) -> None:
    """Validate all holdings lots and ensure at most one base lot."""
    base_count = 0
    for lot in holdings:
        validate_lot_fields(lot.type, lot.price, lot.shares, buy_fee=lot.buy_fee)
        if lot.type == "base":
            base_count += 1
            if base_count > 1:
                raise ValidationError("holdings 中最多只能有一筆 type='base' 的底倉")


def compute_initial_base_shares(
    *,
    budget: Decimal,
    realized_profit: Decimal,
    base_ratio: Decimal,
    initial_price: Decimal,
    realized_fees: Decimal = ZERO,
    fee_schedule: FeeSchedule | None = None,
) -> int:
    """Compute initial base shares respecting Scheme A cash availability and optional buy fee."""
    schedule = FeeSchedule() if fee_schedule is None else validate_fee_schedule(fee_schedule)
    with decimal_context():
        available_budget = budget + realized_profit - realized_fees
        if available_budget <= ZERO:
            return 0
        shares = max(0, floor_int((available_budget * base_ratio) / initial_price))
        if not schedule.is_zero:
            while shares > 0:
                est_fee = estimate_order_fee(shares=shares, price=initial_price, schedule=schedule)
                if Decimal(shares) * initial_price + est_fee <= available_budget:
                    break
                shares -= 1
        return shares


def _solve_grid_exit_retention(
    *,
    lot_shares: int,
    expected_profit: Decimal,
    estimated_exit_price: Decimal,
    buy_fee: Decimal,
    running_pool: Decimal,
    base_ratio: Decimal,
    fee_schedule: FeeSchedule,
) -> tuple[int, int, Decimal, Decimal, Decimal]:
    """Solve retain/sell split and estimated sell fee with 1-step fixed-point refinement.

    Returns `(retain_shares, sell_shares, estimated_sell_fee, expected_net_profit, next_pool)`.
    """
    if lot_shares <= 0 or estimated_exit_price <= ZERO:
        return 0, lot_shares, Decimal("0.00"), expected_profit - buy_fee, running_pool

    sell_shares = lot_shares
    retain_shares = 0
    estimated_sell_fee = Decimal("0.00")
    expected_net_profit = expected_profit - buy_fee
    available_base_pool = running_pool

    for _ in range(2):
        estimated_sell_fee = estimate_order_fee(
            shares=sell_shares,
            price=estimated_exit_price,
            schedule=fee_schedule,
        )
        expected_net_profit = expected_profit - buy_fee - estimated_sell_fee
        pool_addition = expected_net_profit * base_ratio if expected_net_profit > ZERO else ZERO
        available_base_pool = running_pool + pool_addition
        new_retain_shares = min(
            lot_shares,
            max(0, floor_int(available_base_pool / estimated_exit_price)),
        )
        new_sell_shares = lot_shares - new_retain_shares
        retain_shares = new_retain_shares
        if new_sell_shares == sell_shares:
            break
        sell_shares = new_sell_shares
    else:
        estimated_sell_fee = estimate_order_fee(
            shares=sell_shares,
            price=estimated_exit_price,
            schedule=fee_schedule,
        )
        expected_net_profit = expected_profit - buy_fee - estimated_sell_fee
        pool_addition = expected_net_profit * base_ratio if expected_net_profit > ZERO else ZERO
        available_base_pool = running_pool + pool_addition

    next_pool = available_base_pool - Decimal(retain_shares) * estimated_exit_price
    return retain_shares, sell_shares, estimated_sell_fee, expected_net_profit, next_pool


def compute_strategy(strategy_input: StrategyInput) -> StrategyResult:
    """Execute the pure VAG Grid strategy calculation (with Scheme A strict cashflow fees)."""
    symbol = validate_symbol(strategy_input.symbol)
    fee_schedule = validate_fee_schedule(strategy_input.fee_schedule)
    total_grid_levels = validate_core_params(
        budget=strategy_input.budget,
        initial_price=strategy_input.initial_price,
        base_ratio=strategy_input.base_ratio,
        grid_step_atr_mult=strategy_input.grid_step_atr_mult,
        trail_buffer_atr_mult=strategy_input.trail_buffer_atr_mult,
        stop_limit_slippage_atr_mult=strategy_input.stop_limit_slippage_atr_mult,
        take_profit_atr_mult=strategy_input.take_profit_atr_mult,
        max_depth_atr_mult=strategy_input.max_depth_atr_mult,
        realized_profit=strategy_input.realized_profit,
        realized_fees=strategy_input.realized_fees,
        base_profit_pool=strategy_input.base_profit_pool,
    )
    effective_atr_pct, grid_step_pct = validate_atr_params(
        atr_14_pct=strategy_input.atr_14_pct,
        atr_50_pct=strategy_input.atr_50_pct,
        grid_step_atr_mult=strategy_input.grid_step_atr_mult,
    )
    if strategy_input.current_price is not None:
        _ensure_finite(strategy_input.current_price, "current_price")
        if strategy_input.current_price <= ZERO:
            raise ValidationError("current_price 必須大於 0")
    validate_holdings_list(strategy_input.holdings)

    with decimal_context():
        trail_buffer_pct = round_trail_pct(
            strategy_input.trail_buffer_atr_mult * strategy_input.atr_14_pct
        )
        stop_limit_slippage_pct = (
            strategy_input.stop_limit_slippage_atr_mult * strategy_input.atr_14_pct
        )
        take_profit_pct = strategy_input.take_profit_atr_mult * strategy_input.atr_14_pct
        trail_buffer_pct_formatted = round_ratio(trail_buffer_pct)

        # Mode and anchor (fixed to initial_price whenever a position exists)
        if len(strategy_input.holdings) == 0:
            mode: Literal["new", "rebalance"] = "new"
            computed_base_shares = compute_initial_base_shares(
                budget=strategy_input.budget,
                realized_profit=strategy_input.realized_profit,
                realized_fees=strategy_input.realized_fees,
                base_ratio=strategy_input.base_ratio,
                initial_price=strategy_input.initial_price,
                fee_schedule=fee_schedule,
            )
            initial_base_shares: int | None = computed_base_shares
            estimated_base_buy_fee = (
                estimate_order_fee(
                    shares=computed_base_shares,
                    price=strategy_input.initial_price,
                    schedule=fee_schedule,
                )
                if computed_base_shares > 0
                else Decimal("0.00")
            )
            open_buy_fees = estimated_base_buy_fee
            invested_capital = Decimal(computed_base_shares) * strategy_input.initial_price
            anchor_price: Decimal | None = (
                strategy_input.initial_price if computed_base_shares > 0 else None
            )
            filled_grid_count = 0
            effective_lots: list[HoldingLotInput] = (
                [
                    HoldingLotInput(
                        id=None,
                        type="base",
                        price=strategy_input.initial_price,
                        shares=computed_base_shares,
                        filled_at=None,
                        note=None,
                        buy_fee=estimated_base_buy_fee,
                    )
                ]
                if computed_base_shares > 0
                else []
            )
        else:
            mode = "rebalance"
            initial_base_shares = None
            open_buy_fees = sum((lot.buy_fee for lot in strategy_input.holdings), ZERO)
            invested_capital = sum(
                (lot.price * Decimal(lot.shares) for lot in strategy_input.holdings), ZERO
            )
            anchor_price = strategy_input.initial_price
            filled_grid_count = sum(1 for lot in strategy_input.holdings if lot.type == "grid")
            effective_lots = list(strategy_input.holdings)

        total_fees_paid = strategy_input.realized_fees + open_buy_fees
        effective_budget = strategy_input.budget + strategy_input.realized_profit - total_fees_paid
        net_realized_profit = strategy_input.realized_profit - strategy_input.realized_fees
        realized_fee_drag_pct = compute_fee_drag_pct(
            total_fee=strategy_input.realized_fees,
            gross_profit=strategy_input.realized_profit,
        )

        buy_slippage_factor = ONE + trail_buffer_pct
        buy_stop_limit_factor = ONE + stop_limit_slippage_pct
        sell_midpoint_factor = ONE - HALF * trail_buffer_pct

        # Computed lots (parent TP sell order + reverse buy child order).
        # Grid lots accumulate base_profit_pool in ascending take_profit_price order
        # (lowest take-profit sells first), while preserving the caller's original lot order.
        computed_by_index: list[ComputedLot | None] = [None] * len(effective_lots)
        grid_entries: list[tuple[Decimal, int, HoldingLotInput]] = []
        base_shares = 0
        grid_shares = 0
        for lot_index, lot in enumerate(effective_lots):
            if lot.type == "base":
                base_shares += lot.shares
                computed_by_index[lot_index] = ComputedLot(
                    id=lot.id,
                    type="base",
                    price=round_price(lot.price),
                    shares=lot.shares,
                    filled_at=lot.filled_at,
                    note=lot.note,
                    take_profit_price=None,
                    take_profit_trail_pct=None,
                    take_profit_reached=None,
                    expected_profit=None,
                    projected_base_pool=None,
                    retain_shares=0,
                    sell_shares=0,
                    reverse_buy=None,
                    buy_fee=round_price(lot.buy_fee),
                    estimated_sell_fee=None,
                    expected_net_profit=None,
                    fee_drag_pct=None,
                )
            else:
                grid_shares += lot.shares
                lot_take_profit_price = round_price(lot.price * (ONE + take_profit_pct))
                grid_entries.append((lot_take_profit_price, lot_index, lot))

        has_high_fee_drag = False
        running_pool = strategy_input.base_profit_pool
        for lot_take_profit_price, lot_index, lot in sorted(
            grid_entries, key=lambda item: (item[0], item[1])
        ):
            take_profit_reached = (
                (strategy_input.current_price >= lot_take_profit_price)
                if strategy_input.current_price is not None
                else None
            )
            estimated_exit_price = lot_take_profit_price * sell_midpoint_factor
            expected_profit = Decimal(lot.shares) * (estimated_exit_price - lot.price)
            lot_buy_fee = round_price(lot.buy_fee)
            (
                retain_shares,
                sell_shares,
                estimated_sell_fee,
                expected_net_profit,
                running_pool,
            ) = _solve_grid_exit_retention(
                lot_shares=lot.shares,
                expected_profit=expected_profit,
                estimated_exit_price=estimated_exit_price,
                buy_fee=lot_buy_fee,
                running_pool=running_pool,
                base_ratio=strategy_input.base_ratio,
                fee_schedule=fee_schedule,
            )
            lot_total_fee = lot_buy_fee + estimated_sell_fee
            lot_fee_drag_pct = compute_fee_drag_pct(
                total_fee=lot_total_fee,
                gross_profit=expected_profit,
            )
            if is_high_fee_drag(total_fee=lot_total_fee, gross_profit=expected_profit):
                has_high_fee_drag = True

            buy_trigger_price = round_price(lot_take_profit_price * (ONE - grid_step_pct))
            buy_max_price = round_price(buy_trigger_price * buy_slippage_factor)
            buy_stop_limit_price = round_price(buy_max_price * buy_stop_limit_factor)
            computed_by_index[lot_index] = ComputedLot(
                id=lot.id,
                type="grid",
                price=round_price(lot.price),
                shares=lot.shares,
                filled_at=lot.filled_at,
                note=lot.note,
                take_profit_price=lot_take_profit_price,
                take_profit_trail_pct=trail_buffer_pct_formatted,
                take_profit_reached=take_profit_reached,
                expected_profit=round_price(expected_profit),
                projected_base_pool=round_price(running_pool),
                retain_shares=retain_shares,
                sell_shares=sell_shares,
                reverse_buy=ReverseBuyOrder(
                    buy_trigger_price=buy_trigger_price,
                    buy_trail_pct=trail_buffer_pct_formatted,
                    buy_max_price=buy_max_price,
                    buy_stop_limit_price=buy_stop_limit_price,
                    shares=sell_shares,
                ),
                buy_fee=lot_buy_fee,
                estimated_sell_fee=estimated_sell_fee,
                expected_net_profit=round_price(expected_net_profit),
                fee_drag_pct=lot_fee_drag_pct,
            )

        computed_lots: list[ComputedLot] = [item for item in computed_by_index if item is not None]

        total_shares = base_shares + grid_shares
        average_cost = (
            round_price(invested_capital / Decimal(total_shares)) if total_shares > 0 else None
        )

        # Blocking boundary checks & warnings in required order:
        # NO_POSITION, BUDGET_EXHAUSTED, GRID_FULL
        remaining_grid_levels = total_grid_levels - filled_grid_count
        blocking_warnings: list[WarningItem] = []
        if invested_capital <= ZERO:
            blocking_warnings.append(
                WarningItem(code="NO_POSITION", message=WARNING_MESSAGES["NO_POSITION"])
            )
        if effective_budget <= ZERO or invested_capital >= effective_budget:
            blocking_warnings.append(
                WarningItem(
                    code="BUDGET_EXHAUSTED",
                    message=WARNING_MESSAGES["BUDGET_EXHAUSTED"],
                )
            )
        if remaining_grid_levels <= 0:
            blocking_warnings.append(
                WarningItem(code="GRID_FULL", message=WARNING_MESSAGES["GRID_FULL"])
            )

        # Future grid levels: fixed coordinates level = filled_grid_count + 1 .. total_grid_levels
        future_grid: list[FutureGridLevel] = []
        capital_growth_rate: Decimal | None = None
        if not blocking_warnings:
            assert anchor_price is not None
            capital_growth_rate = (effective_budget / invested_capital) ** (
                ONE / Decimal(remaining_grid_levels)
            ) - ONE
            cumulative_expected_cost = ZERO
            step_retention_factor = ONE - grid_step_pct
            buy_midpoint_factor = ONE + HALF * trail_buffer_pct
            take_profit_factor = ONE + take_profit_pct
            growth_factor = ONE + capital_growth_rate

            for step in range(1, remaining_grid_levels + 1):
                level = filled_grid_count + step
                buy_trigger_price = round_price(anchor_price * (step_retention_factor**level))
                buy_max_price = round_price(buy_trigger_price * buy_slippage_factor)
                buy_stop_limit_price = round_price(buy_max_price * buy_stop_limit_factor)
                target_cumulative_capital = (
                    effective_budget
                    if step == remaining_grid_levels
                    else invested_capital * (growth_factor**step)
                )
                level_budget = target_cumulative_capital - (
                    invested_capital + cumulative_expected_cost
                )
                max_unit_cost = buy_trigger_price * buy_slippage_factor
                buy_shares = (
                    max(0, floor_int(level_budget / max_unit_cost)) if max_unit_cost > ZERO else 0
                )
                estimated_buy_fee = estimate_order_fee(
                    shares=buy_shares,
                    price=buy_trigger_price,
                    schedule=fee_schedule,
                )
                if not fee_schedule.is_zero:
                    while buy_shares > 0:
                        if Decimal(buy_shares) * max_unit_cost + estimated_buy_fee <= level_budget:
                            break
                        buy_shares -= 1
                        estimated_buy_fee = estimate_order_fee(
                            shares=buy_shares,
                            price=buy_trigger_price,
                            schedule=fee_schedule,
                        )
                level_expected_cost = (
                    Decimal(buy_shares) * buy_trigger_price * buy_midpoint_factor
                    + estimated_buy_fee
                )
                cumulative_expected_cost += level_expected_cost
                cumulative_investment = round_price(invested_capital + cumulative_expected_cost)
                level_take_profit_price = round_price(buy_trigger_price * take_profit_factor)
                estimated_exit_price = level_take_profit_price * sell_midpoint_factor
                level_expected_profit = Decimal(buy_shares) * (
                    estimated_exit_price - buy_trigger_price
                )
                (
                    level_retain_shares,
                    level_sell_shares,
                    level_estimated_sell_fee,
                    level_expected_net_profit,
                    remaining_base_pool,
                ) = _solve_grid_exit_retention(
                    lot_shares=buy_shares,
                    expected_profit=level_expected_profit,
                    estimated_exit_price=estimated_exit_price,
                    buy_fee=estimated_buy_fee,
                    running_pool=strategy_input.base_profit_pool,
                    base_ratio=strategy_input.base_ratio,
                    fee_schedule=fee_schedule,
                )
                level_total_fee = estimated_buy_fee + level_estimated_sell_fee
                level_fee_drag_pct = (
                    compute_fee_drag_pct(
                        total_fee=level_total_fee,
                        gross_profit=level_expected_profit,
                    )
                    if buy_shares > 0
                    else None
                )
                if buy_shares > 0 and is_high_fee_drag(
                    total_fee=level_total_fee,
                    gross_profit=level_expected_profit,
                ):
                    has_high_fee_drag = True

                breached = (
                    (strategy_input.current_price <= buy_trigger_price)
                    if strategy_input.current_price is not None
                    else None
                )
                future_grid.append(
                    FutureGridLevel(
                        level=level,
                        buy_trigger_price=buy_trigger_price,
                        buy_trail_pct=trail_buffer_pct_formatted,
                        buy_max_price=buy_max_price,
                        buy_stop_limit_price=buy_stop_limit_price,
                        buy_shares=buy_shares,
                        cumulative_investment=cumulative_investment,
                        take_profit_price=level_take_profit_price,
                        breached=breached,
                        reverse_sell=ReverseSellOrder(
                            sell_trigger_price=level_take_profit_price,
                            sell_trail_pct=trail_buffer_pct_formatted,
                            expected_profit=round_price(level_expected_profit),
                            projected_base_pool=round_price(remaining_base_pool),
                            retain_shares=level_retain_shares,
                            sell_shares=level_sell_shares,
                            estimated_sell_fee=level_estimated_sell_fee,
                            expected_net_profit=round_price(level_expected_net_profit),
                            fee_drag_pct=level_fee_drag_pct,
                        ),
                        estimated_buy_fee=estimated_buy_fee,
                    )
                )

        warnings = list(blocking_warnings)
        if has_high_fee_drag:
            warnings.append(
                WarningItem(code="HIGH_FEE_DRAG", message=WARNING_MESSAGES["HIGH_FEE_DRAG"])
            )

        max_safe_drop_pct = round_ratio(ONE - (ONE - grid_step_pct) ** total_grid_levels)
        remaining_coverage_pct = (
            Decimal("0.000000")
            if remaining_grid_levels <= 0
            else round_ratio(ONE - (ONE - grid_step_pct) ** remaining_grid_levels)
        )
        utilization_pct = (
            round_ratio(invested_capital / effective_budget)
            if effective_budget > ZERO
            else (Decimal("1.000000") if invested_capital > ZERO else Decimal("0.000000"))
        )

        params_summary = StrategyParamsSummary(
            effective_atr_pct=round_ratio(effective_atr_pct),
            grid_step_pct=round_ratio(grid_step_pct),
            trail_buffer_pct=trail_buffer_pct_formatted,
            stop_limit_slippage_pct=round_ratio(stop_limit_slippage_pct),
            take_profit_pct=round_ratio(take_profit_pct),
            total_grid_levels=total_grid_levels,
            remaining_grid_levels=remaining_grid_levels,
            max_safe_drop_pct=max_safe_drop_pct,
        )
        dashboard = StrategyDashboard(
            total_shares=total_shares,
            base_shares=base_shares,
            grid_shares=grid_shares,
            average_cost=average_cost,
            budget=round_price(strategy_input.budget),
            realized_profit=round_price(strategy_input.realized_profit),
            effective_budget=round_price(effective_budget),
            base_profit_pool=round_price(strategy_input.base_profit_pool),
            invested_capital=round_price(invested_capital),
            remaining_cash=round_price(effective_budget - invested_capital),
            utilization_pct=utilization_pct,
            remaining_coverage_pct=remaining_coverage_pct,
            anchor_price=round_price(anchor_price) if anchor_price is not None else None,
            warnings=tuple(warnings),
            realized_fees=round_price(strategy_input.realized_fees),
            open_buy_fees=round_price(open_buy_fees),
            total_fees_paid=round_price(total_fees_paid),
            net_realized_profit=round_price(net_realized_profit),
            realized_fee_drag_pct=realized_fee_drag_pct,
        )

        return StrategyResult(
            symbol=symbol,
            mode=mode,
            initial_base_shares=initial_base_shares,
            filled_grid_count=filled_grid_count,
            capital_growth_rate=capital_growth_rate,
            params_summary=params_summary,
            dashboard=dashboard,
            holdings=tuple(computed_lots),
            future_grid=tuple(future_grid),
            fee_schedule=fee_schedule,
        )


def compute_settlement(
    *,
    lot_type: str,
    lot_price: Decimal,
    lot_shares: int,
    exit_price: Decimal,
    retain_shares: int | None,
    base_ratio: Decimal,
    realized_profit: Decimal,
    base_profit_pool: Decimal,
    existing_base_shares: int | None,
    existing_base_price: Decimal | None,
    buy_fee: Decimal = ZERO,
    exit_fee: Decimal = ZERO,
    realized_fees: Decimal = ZERO,
) -> SettlementCalculation:
    """Pure settlement calculation for closing a grid lot at `exit_price` with fee deduction."""
    if lot_type != "grid":
        raise ValidationError("僅可對 type='grid' 的持股進行停利結算")
    _ensure_finite(exit_price, "exit_price")
    if exit_price <= lot_price:
        raise ValidationError("exit_price 必須大於該筆持股成交價")
    rounded_buy_fee = validate_fee_amount(buy_fee, "buy_fee")
    rounded_exit_fee = validate_fee_amount(exit_fee, "exit_fee")
    rounded_realized_fees = validate_fee_amount(realized_fees, "realized_fees")

    with decimal_context():
        gross_gain = Decimal(lot_shares) * (exit_price - lot_price)
        total_fee = rounded_buy_fee + rounded_exit_fee
        net_gain = gross_gain - total_fee
        pool_addition = net_gain * base_ratio if net_gain > ZERO else ZERO
        available_base_pool = base_profit_pool + pool_addition

        if retain_shares is None:
            actual_retain_shares = min(
                lot_shares, max(0, floor_int(available_base_pool / exit_price))
            )
        else:
            if isinstance(retain_shares, bool) or not isinstance(retain_shares, int):
                raise ValidationError("retain_shares 必須為整數")
            if retain_shares < 0 or retain_shares > lot_shares:
                raise ValidationError(f"retain_shares 必須介於 0 與 {lot_shares} 之間")
            if Decimal(retain_shares) * exit_price > available_base_pool:
                raise ValidationError("retain_shares × exit_price 超過可用底倉獲利池金額")
            actual_retain_shares = retain_shares

        sell_shares = lot_shares - actual_retain_shares
        rounded_gross_gain = round_price(gross_gain)
        rounded_total_fee = round_price(total_fee)
        rounded_net_gain = round_price(net_gain)
        new_realized_profit = round_price(realized_profit + gross_gain)
        new_realized_fees = round_price(rounded_realized_fees + total_fee)
        new_base_profit_pool = round_price(
            available_base_pool - Decimal(actual_retain_shares) * exit_price
        )
        fee_drag_pct = compute_fee_drag_pct(total_fee=total_fee, gross_profit=gross_gain)

        new_base_shares: int | None = existing_base_shares
        new_base_price: Decimal | None = existing_base_price
        if actual_retain_shares > 0:
            if existing_base_shares is not None and existing_base_price is not None:
                total_base_shares = existing_base_shares + actual_retain_shares
                weighted_cost = (
                    Decimal(existing_base_shares) * existing_base_price
                    + Decimal(actual_retain_shares) * exit_price
                )
                new_base_shares = total_base_shares
                new_base_price = round_price(weighted_cost / Decimal(total_base_shares))
            else:
                new_base_shares = actual_retain_shares
                new_base_price = round_price(exit_price)

        return SettlementCalculation(
            realized_gain=rounded_gross_gain,
            retain_shares=actual_retain_shares,
            sell_shares=sell_shares,
            new_realized_profit=new_realized_profit,
            new_base_profit_pool=new_base_profit_pool,
            new_base_shares=new_base_shares,
            new_base_price=new_base_price,
            gross_gain=rounded_gross_gain,
            buy_fee=rounded_buy_fee,
            sell_fee=rounded_exit_fee,
            total_fee=rounded_total_fee,
            net_gain=rounded_net_gain,
            fee_drag_pct=fee_drag_pct,
            new_realized_fees=new_realized_fees,
        )
