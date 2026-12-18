"""Stable error codes.

Every failure that can reach a client carries a machine code, a human message, a
retryable flag and an optional detail payload. This is the one contract the UI,
the API and the workers all branch on — no string matching on messages anywhere.
"""

from __future__ import annotations

from typing import Any


class TwistclipError(Exception):
    """Base for every error the product raises deliberately."""

    code: str = "internal"
    status: int = 500
    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        detail: Any = None,
        code: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.detail is not None:
            out["detail"] = self.detail
        return out


class ValidationError(TwistclipError):
    code = "invalid_request"
    status = 400


class NotFound(TwistclipError):
    code = "not_found"
    status = 404


class Conflict(TwistclipError):
    code = "conflict"
    status = 409


class EntitlementError(TwistclipError):
    code = "entitlement_exceeded"
    status = 402


class TooLong(EntitlementError):
    code = "too_long"


class QuotaExceeded(EntitlementError):
    code = "quota_exceeded"


class MediaError(TwistclipError):
    code = "media_error"
    status = 422


class SourceUnavailable(MediaError):
    code = "source_unavailable"
    retryable = True


class RenderFailed(MediaError):
    code = "render_failed"
    retryable = True


class ProviderUnavailable(TwistclipError):
    code = "provider_unavailable"
    status = 503
    retryable = True


class Cancelled(TwistclipError):
    code = "cancelled"
    status = 409


class Unauthorized(TwistclipError):
    code = "unauthorized"
    status = 401
