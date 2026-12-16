"""Integration error taxonomy (ARCHITECTURE 4.2).

Adapters translate every provider or transport failure into one of these classes;
provider exceptions never escape an adapter. Three families:

* `TransientError` (`retryable=True`): timeouts, 429, 5xx, connection failures.
* `PermanentError` (`retryable=False`): authentication, not found, invalid request or
  response, oversize. Retrying cannot help.
* `PolicyDeniedError` (`retryable=False`): the call was refused before any request
  (Gatekeeper/quota/flag, or the SSRF guard). Never retried.

Messages are safe to log: they never contain credentials, query strings or bodies.
"""

from __future__ import annotations


class IntegrationError(Exception):
    """Base class; `provider` and `operation` identify the failing call."""

    retryable: bool = False

    def __init__(self, message: str, *, provider: str = "", operation: str = "") -> None:
        super().__init__(message)
        self.provider = provider
        self.operation = operation


class TransientError(IntegrationError):
    retryable = True

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        operation: str = "",
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, provider=provider, operation=operation)
        self.retry_after = retry_after


class Timeout(TransientError):
    """Connect, read or total timeout."""


class RateLimited(TransientError):
    """HTTP 429 or a provider quota response."""


class Unavailable(TransientError):
    """5xx, connection refused or reset."""


class PermanentError(IntegrationError):
    retryable = False


class AuthenticationFailed(PermanentError):
    """HTTP 401 or 403: credentials missing or rejected."""


class NotFound(PermanentError):
    """HTTP 404 or 410."""


class InvalidRequest(PermanentError):
    """Other 4xx: the request itself is wrong."""


class InvalidResponse(PermanentError):
    """The response failed validation (shape, encoding, content)."""


class ResponseTooLarge(InvalidResponse):
    """The response exceeded the configured size cap."""


class PolicyDeniedError(IntegrationError):
    """The call was denied before any request was made."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        operation: str = "",
        reason: str = "denied",
        retry_after: float | None = None,
        fallback: str | None = None,
    ) -> None:
        super().__init__(message, provider=provider, operation=operation)
        self.reason = reason
        self.retry_after = retry_after
        self.fallback = fallback


class SsrfBlocked(PolicyDeniedError):
    """The URL, resolved address or redirect target violates the SSRF guard (NFR-SEC-017)."""


def error_from_status(
    status: int, *, provider: str, operation: str, retry_after: float | None = None
) -> IntegrationError:
    """Map a non-success HTTP status to the taxonomy."""
    ids = {"provider": provider, "operation": operation}
    text = f"{provider}.{operation} returned HTTP {status}"
    if status == 429:
        return RateLimited(text, retry_after=retry_after, **ids)
    if status == 408:
        return Timeout(text, retry_after=retry_after, **ids)
    if status >= 500:
        return Unavailable(text, retry_after=retry_after, **ids)
    if status in (401, 403):
        return AuthenticationFailed(text, **ids)
    if status in (404, 410):
        return NotFound(text, **ids)
    return InvalidRequest(text, **ids)
