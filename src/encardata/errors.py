"""Exceptions raised by the encardata client."""

from __future__ import annotations

from typing import Any, Optional


class EncardataError(Exception):
    """An error answered by the API, or a transport failure.

    ``code`` is the API's machine-readable code (``invalid_api_key``,
    ``rate_limited``, ``plan_upgrade_required`` ...), ``status`` the HTTP status
    (``None`` for network errors) and ``body`` the decoded error envelope.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "error",
        status: Optional[int] = None,
        docs: Optional[str] = None,
        body: Any = None,
        retry_after: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.docs = docs
        self.body = body
        self.retry_after = retry_after

    def __str__(self) -> str:
        prefix = f"[{self.status} {self.code}]" if self.status else f"[{self.code}]"
        return f"{prefix} {self.message}"


class AuthenticationError(EncardataError):
    """Missing, invalid or suspended API key (401/403 on auth)."""


class PlanError(EncardataError):
    """The endpoint or filter needs a higher plan (``plan_upgrade_required``)."""


class RateLimitError(EncardataError):
    """Per-minute burst or daily quota exceeded (429). See ``retry_after``."""


class NotFoundError(EncardataError):
    """The car, report, webhook or order does not exist (404)."""


class ValidationError(EncardataError):
    """A parameter was rejected (422). ``body['error']['errors']`` has details."""


class CursorExpiredError(EncardataError):
    """The /changes cursor is older than the 30-day window (410)."""


_BY_CODE = {
    "missing_api_key": AuthenticationError,
    "invalid_api_key": AuthenticationError,
    "client_suspended": AuthenticationError,
    "plan_upgrade_required": PlanError,
    "rate_limited": RateLimitError,
    "daily_quota_exceeded": RateLimitError,
    "not_found": NotFoundError,
    "validation_failed": ValidationError,
    "result_window_exceeded": PlanError,
    "cursor_expired": CursorExpiredError,
}


def error_for(status: int, body: Any, retry_after: Optional[float] = None) -> EncardataError:
    """Build the most specific exception for an error response."""
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        code = str(err.get("code") or "error")
        message = str(err.get("message") or f"HTTP {status}")
        docs = err.get("docs")
    else:
        code, message, docs = "http_error", f"HTTP {status}", None
    cls = _BY_CODE.get(code)
    if cls is None:
        cls = {401: AuthenticationError, 404: NotFoundError, 410: CursorExpiredError, 422: ValidationError, 429: RateLimitError}.get(status, EncardataError)
    return cls(message, code=code, status=status, docs=docs, body=body, retry_after=retry_after)
