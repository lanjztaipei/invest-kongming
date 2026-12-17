"""Pure US equity/ETF broker fee estimation and fee-drag helpers (Decimal-only, no I/O)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final, Literal

from app.core.decimal_utils import ONE, ZERO, decimal_context, round_price, round_ratio
from app.core.errors import ValidationError

FeePreset = Literal["zero", "ibkr_tiered", "ibkr_fixed", "percentage", "custom"]

VALID_FEE_PRESETS: Final[frozenset[str]] = frozenset(
    {"zero", "ibkr_tiered", "ibkr_fixed", "percentage", "custom"}
)

FEE_DRAG_WARN_THRESHOLD: Final[Decimal] = Decimal("0.05")
FEE_DRAG_HIGH_THRESHOLD: Final[Decimal] = Decimal("0.15")

_UNSET_MAX_PCT: Final[object] = object()


@dataclass(frozen=True)
class FeeSchedule:
    """Parameterized broker fee schedule supporting per-share, percentage, min, and max cap."""

    preset: FeePreset = "zero"
    per_share: Decimal = ZERO
    rate_pct: Decimal = ZERO
    min_fee: Decimal = ZERO
    max_pct: Decimal | None = None

    @property
    def is_zero(self) -> bool:
        return self.per_share == ZERO and self.rate_pct == ZERO and self.min_fee == ZERO


FEE_PRESET_DEFAULTS: Final[dict[FeePreset, FeeSchedule]] = {
    "zero": FeeSchedule(
        preset="zero",
        per_share=Decimal("0"),
        rate_pct=Decimal("0"),
        min_fee=Decimal("0"),
        max_pct=None,
    ),
    "ibkr_tiered": FeeSchedule(
        preset="ibkr_tiered",
        per_share=Decimal("0.0035"),
        rate_pct=Decimal("0"),
        min_fee=Decimal("0.35"),
        max_pct=Decimal("0.01"),
    ),
    "ibkr_fixed": FeeSchedule(
        preset="ibkr_fixed",
        per_share=Decimal("0.005"),
        rate_pct=Decimal("0"),
        min_fee=Decimal("1.00"),
        max_pct=Decimal("0.01"),
    ),
    "percentage": FeeSchedule(
        preset="percentage",
        per_share=Decimal("0"),
        rate_pct=Decimal("0.0015"),
        min_fee=Decimal("15.00"),
        max_pct=None,
    ),
    "custom": FeeSchedule(
        preset="custom",
        per_share=Decimal("0"),
        rate_pct=Decimal("0"),
        min_fee=Decimal("0"),
        max_pct=None,
    ),
}


def _ensure_finite_fee_decimal(value: Decimal, field_name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValidationError(f"{field_name} 必須為有限數值")


def validate_fee_amount(value: Decimal, field_name: str) -> Decimal:
    """Validate a non-negative finite fee amount and round to 2 decimals."""
    _ensure_finite_fee_decimal(value, field_name)
    if value < ZERO:
        raise ValidationError(f"{field_name} 必須大於或等於 0")
    return round_price(value)


def validate_fee_schedule(schedule: FeeSchedule) -> FeeSchedule:
    """Validate FeeSchedule invariants."""
    if schedule.preset not in VALID_FEE_PRESETS:
        raise ValidationError(f"不支援的手續費範本：{schedule.preset}")

    _ensure_finite_fee_decimal(schedule.per_share, "fee_per_share")
    _ensure_finite_fee_decimal(schedule.rate_pct, "fee_rate_pct")
    _ensure_finite_fee_decimal(schedule.min_fee, "fee_min")

    if schedule.per_share < ZERO:
        raise ValidationError("fee_per_share 必須大於或等於 0")
    if schedule.rate_pct < ZERO or schedule.rate_pct >= ONE:
        raise ValidationError("fee_rate_pct 必須介於 [0, 1) 之間")
    if schedule.min_fee < ZERO:
        raise ValidationError("fee_min 必須大於或等於 0")
    if schedule.max_pct is not None:
        _ensure_finite_fee_decimal(schedule.max_pct, "fee_max_pct")
        if schedule.max_pct <= ZERO or schedule.max_pct > ONE:
            raise ValidationError("fee_max_pct 必須介於 (0, 1] 之間")

    if schedule.preset == "zero" and not schedule.is_zero:
        raise ValidationError("fee_preset='zero' 時手續費率與最低手續費必須為 0")

    return schedule


def resolve_fee_schedule(
    *,
    preset: FeePreset = "zero",
    per_share: Decimal | None = None,
    rate_pct: Decimal | None = None,
    min_fee: Decimal | None = None,
    max_pct: Decimal | None | object = _UNSET_MAX_PCT,
) -> FeeSchedule:
    """Build and validate a FeeSchedule from a preset with optional numeric overrides."""
    if preset not in VALID_FEE_PRESETS:
        raise ValidationError(f"不支援的手續費範本：{preset}")

    defaults = FEE_PRESET_DEFAULTS[preset]
    resolved_max_pct: Decimal | None
    if max_pct is _UNSET_MAX_PCT:
        resolved_max_pct = defaults.max_pct
    else:
        assert max_pct is None or isinstance(max_pct, Decimal)
        resolved_max_pct = max_pct

    schedule = FeeSchedule(
        preset=preset,
        per_share=defaults.per_share if per_share is None else per_share,
        rate_pct=defaults.rate_pct if rate_pct is None else rate_pct,
        min_fee=defaults.min_fee if min_fee is None else min_fee,
        max_pct=resolved_max_pct,
    )
    return validate_fee_schedule(schedule)


def estimate_order_fee(
    *,
    shares: int,
    price: Decimal,
    schedule: FeeSchedule,
) -> Decimal:
    """Estimate single-leg order fee using unified per-share + rate + min + max-cap formula.

    Rule order matches IBKR: apply `max(raw, min_fee)` first, then cap at `notional * max_pct`
    if `max_pct` is configured. Returns `$0.00` when `shares <= 0`, `price <= 0`, or schedule is zero.
    """
    validate_fee_schedule(schedule)
    _ensure_finite_fee_decimal(price, "price")
    if isinstance(shares, bool) or not isinstance(shares, int) or shares < 0:
        raise ValidationError("shares 必須為 >= 0 的整數")
    if shares == 0 or price <= ZERO or schedule.is_zero:
        return Decimal("0.00")

    with decimal_context():
        notional = Decimal(shares) * price
        raw_fee = Decimal(shares) * schedule.per_share + notional * schedule.rate_pct
        fee = max(raw_fee, schedule.min_fee)
        if schedule.max_pct is not None:
            fee = min(fee, notional * schedule.max_pct)
        return round_price(fee)


def compute_fee_drag_pct(*, total_fee: Decimal, gross_profit: Decimal) -> Decimal | None:
    """Compute fee drag ratio (`total_fee / gross_profit`), returning None when gross_profit <= 0."""
    _ensure_finite_fee_decimal(total_fee, "total_fee")
    _ensure_finite_fee_decimal(gross_profit, "gross_profit")
    if gross_profit <= ZERO:
        return None
    with decimal_context():
        return round_ratio(total_fee / gross_profit)


def is_high_fee_drag(
    *,
    total_fee: Decimal,
    gross_profit: Decimal,
    threshold: Decimal = FEE_DRAG_HIGH_THRESHOLD,
) -> bool:
    """Return True when fees are positive and exceed `threshold` of gross profit (or make net <= 0)."""
    _ensure_finite_fee_decimal(total_fee, "total_fee")
    _ensure_finite_fee_decimal(gross_profit, "gross_profit")
    if total_fee <= ZERO:
        return False
    if gross_profit <= ZERO:
        return True
    with decimal_context():
        return (total_fee / gross_profit) > threshold
