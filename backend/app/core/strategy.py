"""Pure buy-only grid planning strategy engine (Decimal-only, no I/O, no FastAPI)."""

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
    estimate_order_fee,
    validate_fee_amount,
    validate_fee_schedule,
)

SYMBOL_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,10}$")

HALF = Decimal("0.5")
MAX_GRID_LEVELS = 100

DEFAULT_BASE_RATIO = Decimal("0.30")
DEFAULT_GRID_STEP_PCT = Decimal("0.02")
DEFAULT_TRAIL_BUFFER_PCT = Decimal("0.005")
DEFAULT_STOP_LIMIT_SLIPPAGE_PCT = Decimal("0.002")
DEFAULT_MAX_DEPTH_PCT = Decimal("0.20")

WARNING_MESSAGES: dict[str, str] = {
    "NO_POSITION": "目前無持股部位（底倉股數為 0），無法計算未來加碼網格。",
    "BUDGET_EXHAUSTED": "目前已投入資金已達或超過有效總預算，無法產生未來加碼網格。",
    "GRID_FULL": "已成交網格層數已達上限，無剩餘可掛單網格層數。",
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
    base_ratio: Decimal = DEFAULT_BASE_RATIO
    grid_step_pct: Decimal = DEFAULT_GRID_STEP_PCT
    trail_buffer_pct: Decimal = DEFAULT_TRAIL_BUFFER_PCT
    stop_limit_slippage_pct: Decimal = DEFAULT_STOP_LIMIT_SLIPPAGE_PCT
    max_depth_pct: Decimal = DEFAULT_MAX_DEPTH_PCT
    fee_schedule: FeeSchedule = field(default_factory=FeeSchedule)
    holdings: tuple[HoldingLotInput, ...] = field(default_factory=tuple)
    current_price: Decimal | None = None


@dataclass(frozen=True)
class ComputedLot:
    id: str | None
    type: Literal["base", "grid"]
    price: Decimal
    shares: int
    filled_at: str | None
    note: str | None
    buy_fee: Decimal = ZERO


@dataclass(frozen=True)
class FutureGridLevel:
    level: int
    buy_trigger_price: Decimal
    buy_trail_pct: Decimal
    buy_max_price: Decimal
    buy_stop_limit_price: Decimal
    buy_shares: int
    cumulative_investment: Decimal
    breached: bool | None
    estimated_buy_fee: Decimal = ZERO


@dataclass(frozen=True)
class StrategyParamsSummary:
    grid_step_pct: Decimal
    trail_buffer_pct: Decimal
    stop_limit_slippage_pct: Decimal
    max_depth_pct: Decimal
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
    open_buy_fees: Decimal
    effective_budget: Decimal
    invested_capital: Decimal
    remaining_cash: Decimal
    utilization_pct: Decimal
    remaining_coverage_pct: Decimal
    anchor_price: Decimal | None
    warnings: tuple[WarningItem, ...]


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
    grid_step_pct: Decimal,
    trail_buffer_pct: Decimal,
    stop_limit_slippage_pct: Decimal,
    max_depth_pct: Decimal,
) -> int:
    """Validate percentage-driven strategy parameters and return total_grid_levels.

    ``total_grid_levels`` uses geometric log floor:
    ``max(1, floor(ln(1 - max_depth_pct) / ln(1 - grid_step_pct)))``
    so that the actual compound safe drop stays tight under ``max_depth_pct``.
    """
    for value, name in (
        (budget, "budget"),
        (initial_price, "initial_price"),
        (base_ratio, "base_ratio"),
        (grid_step_pct, "grid_step_pct"),
        (trail_buffer_pct, "trail_buffer_pct"),
        (stop_limit_slippage_pct, "stop_limit_slippage_pct"),
        (max_depth_pct, "max_depth_pct"),
    ):
        _ensure_finite(value, name)

    if budget <= ZERO:
        raise ValidationError("budget 必須大於 0")
    if initial_price <= ZERO:
        raise ValidationError("initial_price 必須大於 0")
    if base_ratio <= ZERO or base_ratio > ONE:
        raise ValidationError("base_ratio 必須介於 (0, 1]")
    if grid_step_pct <= ZERO or grid_step_pct >= ONE:
        raise ValidationError("grid_step_pct 必須介於 (0, 1)")
    if trail_buffer_pct < ZERO or trail_buffer_pct >= ONE:
        raise ValidationError("trail_buffer_pct 必須介於 [0, 1)")
    if stop_limit_slippage_pct < ZERO or stop_limit_slippage_pct >= ONE:
        raise ValidationError("stop_limit_slippage_pct 必須介於 [0, 1)")
    if max_depth_pct <= ZERO or max_depth_pct >= ONE:
        raise ValidationError("max_depth_pct 必須介於 (0, 1)")

    with decimal_context():
        raw_grid_levels = floor_int((ONE - max_depth_pct).ln() / (ONE - grid_step_pct).ln())
    if raw_grid_levels > MAX_GRID_LEVELS:
        raise ValidationError(
            f"⌊ln(1 - max_depth_pct) / ln(1 - grid_step_pct)⌋ = {raw_grid_levels} "
            f"不可超過 {MAX_GRID_LEVELS}"
        )
    return max(1, raw_grid_levels)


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
    base_ratio: Decimal,
    initial_price: Decimal,
    fee_schedule: FeeSchedule | None = None,
) -> int:
    """Compute initial base shares respecting budget and optional buy fee."""
    schedule = FeeSchedule() if fee_schedule is None else validate_fee_schedule(fee_schedule)
    with decimal_context():
        if budget <= ZERO:
            return 0
        shares = max(0, floor_int((budget * base_ratio) / initial_price))
        if not schedule.is_zero:
            while shares > 0:
                est_fee = estimate_order_fee(shares=shares, price=initial_price, schedule=schedule)
                if Decimal(shares) * initial_price + est_fee <= budget:
                    break
                shares -= 1
        return shares


def compute_strategy(strategy_input: StrategyInput) -> StrategyResult:
    """Execute pure buy-only percentage-driven grid planning."""
    symbol = validate_symbol(strategy_input.symbol)
    fee_schedule = validate_fee_schedule(strategy_input.fee_schedule)
    total_grid_levels = validate_core_params(
        budget=strategy_input.budget,
        initial_price=strategy_input.initial_price,
        base_ratio=strategy_input.base_ratio,
        grid_step_pct=strategy_input.grid_step_pct,
        trail_buffer_pct=strategy_input.trail_buffer_pct,
        stop_limit_slippage_pct=strategy_input.stop_limit_slippage_pct,
        max_depth_pct=strategy_input.max_depth_pct,
    )
    if strategy_input.current_price is not None:
        _ensure_finite(strategy_input.current_price, "current_price")
        if strategy_input.current_price <= ZERO:
            raise ValidationError("current_price 必須大於 0")
    validate_holdings_list(strategy_input.holdings)

    with decimal_context():
        grid_step_pct = strategy_input.grid_step_pct
        trail_buffer_pct = round_trail_pct(strategy_input.trail_buffer_pct)
        stop_limit_slippage_pct = strategy_input.stop_limit_slippage_pct
        max_depth_pct = strategy_input.max_depth_pct
        trail_buffer_pct_formatted = round_ratio(trail_buffer_pct)

        # Mode and anchor (fixed to initial_price whenever a position exists)
        if len(strategy_input.holdings) == 0:
            mode: Literal["new", "rebalance"] = "new"
            computed_base_shares = compute_initial_base_shares(
                budget=strategy_input.budget,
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

        effective_budget = strategy_input.budget - open_buy_fees

        computed_lots: list[ComputedLot] = []
        base_shares = 0
        grid_shares = 0
        for lot in effective_lots:
            if lot.type == "base":
                base_shares += lot.shares
            else:
                grid_shares += lot.shares
            computed_lots.append(
                ComputedLot(
                    id=lot.id,
                    type=lot.type,
                    price=round_price(lot.price),
                    shares=lot.shares,
                    filled_at=lot.filled_at,
                    note=lot.note,
                    buy_fee=round_price(lot.buy_fee),
                )
            )

        total_shares = base_shares + grid_shares
        average_cost = (
            round_price(invested_capital / Decimal(total_shares)) if total_shares > 0 else None
        )

        # Blocking boundary checks & warnings in required order:
        # NO_POSITION, BUDGET_EXHAUSTED, GRID_FULL
        remaining_grid_levels = total_grid_levels - filled_grid_count
        warnings: list[WarningItem] = []
        if invested_capital <= ZERO:
            warnings.append(
                WarningItem(code="NO_POSITION", message=WARNING_MESSAGES["NO_POSITION"])
            )
        if effective_budget <= ZERO or invested_capital >= effective_budget:
            warnings.append(
                WarningItem(
                    code="BUDGET_EXHAUSTED",
                    message=WARNING_MESSAGES["BUDGET_EXHAUSTED"],
                )
            )
        if remaining_grid_levels <= 0:
            warnings.append(WarningItem(code="GRID_FULL", message=WARNING_MESSAGES["GRID_FULL"]))

        # Future buy grid levels: fixed coordinates level = filled_grid_count + 1 .. total_grid_levels
        future_grid: list[FutureGridLevel] = []
        capital_growth_rate: Decimal | None = None
        if not warnings:
            assert anchor_price is not None
            capital_growth_rate = (effective_budget / invested_capital) ** (
                ONE / Decimal(remaining_grid_levels)
            ) - ONE
            cumulative_expected_cost = ZERO
            step_retention_factor = ONE - grid_step_pct
            buy_slippage_factor = ONE + trail_buffer_pct
            buy_stop_limit_factor = ONE + stop_limit_slippage_pct
            buy_midpoint_factor = ONE + HALF * trail_buffer_pct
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
                        breached=breached,
                        estimated_buy_fee=estimated_buy_fee,
                    )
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
            grid_step_pct=round_ratio(grid_step_pct),
            trail_buffer_pct=trail_buffer_pct_formatted,
            stop_limit_slippage_pct=round_ratio(stop_limit_slippage_pct),
            max_depth_pct=round_ratio(max_depth_pct),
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
            open_buy_fees=round_price(open_buy_fees),
            effective_budget=round_price(effective_budget),
            invested_capital=round_price(invested_capital),
            remaining_cash=round_price(effective_budget - invested_capital),
            utilization_pct=utilization_pct,
            remaining_coverage_pct=remaining_coverage_pct,
            anchor_price=round_price(anchor_price) if anchor_price is not None else None,
            warnings=tuple(warnings),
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
