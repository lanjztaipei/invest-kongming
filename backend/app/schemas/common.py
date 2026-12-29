"""Common schema types and strict Decimal/int validators."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator

from app.core.decimal_utils import to_decimal
from app.core.errors import ValidationError


def _parse_decimal(value: Any) -> Decimal:
    try:
        return to_decimal(value)
    except ValidationError as exc:
        raise ValueError(exc.message) from exc


def _parse_strict_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("必須為整數")
    return value


DecimalInput = Annotated[Decimal, BeforeValidator(_parse_decimal)]
StrictIntInput = Annotated[int, BeforeValidator(_parse_strict_int)]


class WarningSchema(BaseModel):
    code: str
    message: str
