"""Domain exception hierarchy mapped to standardized API errors."""

from __future__ import annotations


class DomainError(Exception):
    """Base domain error with HTTP status code and machine-readable code."""

    status_code: int = 400
    code: str = "DOMAIN_ERROR"

    def __init__(
        self, message: str, *, code: str | None = None, status_code: int | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code


class ValidationError(DomainError):
    """HTTP 422 validation error."""

    status_code = 422
    code = "VALIDATION_ERROR"


class NotFoundError(DomainError):
    """HTTP 404 resource not found error."""

    status_code = 404
    code = "NOT_FOUND"


class BaseLotExistsError(DomainError):
    """HTTP 409 conflict when a symbol already has a base lot."""

    status_code = 409
    code = "BASE_LOT_EXISTS"


class ForbiddenError(DomainError):
    """HTTP 403 forbidden error when an action is disabled in the current mode."""

    status_code = 403
    code = "FORBIDDEN"


class MarketDataUnavailableError(DomainError):
    """HTTP 503 error when upstream market data fails and no fallback is available."""

    status_code = 503
    code = "MARKET_DATA_UNAVAILABLE"


class OrderStateError(DomainError):
    """HTTP 409 conflict when an order state transition is invalid."""

    status_code = 409
    code = "INVALID_ORDER_STATE"


class IdempotencyConflictError(DomainError):
    """HTTP 409 conflict when an idempotency key is reused with different orders."""

    status_code = 409
    code = "IDEMPOTENCY_CONFLICT"


class RateLimitExceededError(DomainError):
    """HTTP 429 error when a client exceeds configured rate limits."""

    status_code = 429
    code = "RATE_LIMITED"

    def __init__(
        self,
        message: str = "請求過於頻繁，請稍後再試",
        *,
        retry_after_seconds: int | None = None,
        code: str | None = None,
    ) -> None:
        super().__init__(message, code=code)
        self.retry_after_seconds = retry_after_seconds


class QuotaExceededError(DomainError):
    """HTTP 403 error when a demo session exceeds configured storage capacity limits."""

    status_code = 403
    code = "DEMO_QUOTA_EXCEEDED"
