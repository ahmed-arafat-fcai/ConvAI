"""Normalized application error hierarchy.

Errors carry a stable machine-readable ``code`` and an HTTP status code so API
routes can render a consistent envelope without leaking internal details.
"""
from __future__ import annotations

from typing import Any


class ConvAIError(Exception):
    """Base class for expected application failures."""

    code = "internal_error"
    status_code = 500
    default_message = "Unexpected application error"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}
        super().__init__(self.message)


class DomainValidationError(ConvAIError):
    code = "validation_error"
    status_code = 422
    default_message = "Invalid input"


class InvalidStateTransitionError(DomainValidationError):
    code = "invalid_state_transition"
    default_message = "The requested state transition is not allowed"


class NotFoundError(ConvAIError):
    code = "not_found"
    status_code = 404
    default_message = "Resource not found"


class ConflictError(ConvAIError):
    code = "conflict"
    status_code = 409
    default_message = "Resource conflict"


class AuthenticationError(ConvAIError):
    code = "unauthenticated"
    status_code = 401
    default_message = "Authentication required"


class AuthorizationError(ConvAIError):
    code = "forbidden"
    status_code = 403
    default_message = "You do not have permission to perform this action"


class RateLimitError(ConvAIError):
    code = "rate_limited"
    status_code = 429
    default_message = "Too many requests"


class PayloadTooLargeError(ConvAIError):
    code = "payload_too_large"
    status_code = 413
    default_message = "Request payload is too large"


class ConfigurationError(ConvAIError):
    code = "configuration_error"
    status_code = 500
    default_message = "Application is not configured correctly"


class ExternalServiceError(ConvAIError):
    code = "external_service_error"
    status_code = 502
    default_message = "An external dependency failed"


class ServiceUnavailableError(ConvAIError):
    code = "service_unavailable"
    status_code = 503
    default_message = "Service is temporarily unavailable"


def error_envelope(
    code: str,
    message: str,
    *,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the public API error body."""
    payload: dict[str, Any] = {"code": code, "message": message}
    if request_id:
        payload["request_id"] = request_id
    if details:
        payload["details"] = details
    return {"error": payload}
