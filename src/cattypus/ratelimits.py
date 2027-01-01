"""Reading GitHub's rate limits from its responses."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from .events import RateLimitStatus

__all__ = [
    "is_primary_limit",
    "limit_resource",
    "limit_status",
    "reset_time",
    "secondary_limit_wait",
    "time_after",
]

_REMAINING_HEADER = "X-RateLimit-Remaining"
_RESET_HEADER = "X-RateLimit-Reset"
_RESOURCE_HEADER = "X-RateLimit-Resource"
_RETRY_AFTER_HEADER = "Retry-After"

# GitHub's advice when it asks for a pause without saying how long.
_UNSPECIFIED_WAIT_SECONDS = 60
_MIN_WAIT_SECONDS = 1

_REFUSALS = {HTTPStatus.FORBIDDEN, HTTPStatus.TOO_MANY_REQUESTS}
_PRIMARY_MESSAGE = "rate limit exceeded"
_SECONDARY_MESSAGE = "secondary rate limit"


def secondary_limit_wait(
    status: int, headers: Mapping[str, str], message: str | None
) -> int | None:
    """Return how many seconds GitHub asked to wait, or None if it didn't.

    A used-up primary limit is never one of these: no short wait can help.
    """
    if status not in _REFUSALS or _int_header(headers, _REMAINING_HEADER) == 0:
        return None
    if _RETRY_AFTER_HEADER in headers:
        asked = _int_header(headers, _RETRY_AFTER_HEADER)
        if asked is None:
            return _UNSPECIFIED_WAIT_SECONDS
        return max(asked, _MIN_WAIT_SECONDS)
    if status == HTTPStatus.TOO_MANY_REQUESTS:
        return _UNSPECIFIED_WAIT_SECONDS
    if _SECONDARY_MESSAGE in (message or "").lower():
        return _UNSPECIFIED_WAIT_SECONDS
    return None


def is_primary_limit(
    status: int, headers: Mapping[str, str], message: str | None
) -> bool:
    """Whether GitHub refused because a limit is used up until it resets.

    Call :func:`secondary_limit_wait` first: this takes any other refusal that
    mentions a rate limit to be a primary one.
    """
    return status in _REFUSALS and (
        _int_header(headers, _REMAINING_HEADER) == 0
        or _PRIMARY_MESSAGE in (message or "").lower()
    )


def limit_resource(headers: Mapping[str, str]) -> str | None:
    """Return GitHub's name for the limit a request spent from."""
    return headers.get(_RESOURCE_HEADER)


def limit_status(headers: Mapping[str, str]) -> RateLimitStatus | None:
    """Return what the headers say about a limit, or None if nothing."""
    remaining = _int_header(headers, _REMAINING_HEADER)
    if remaining is None:
        return None
    return RateLimitStatus(remaining=remaining, reset_at=reset_time(headers))


def reset_time(headers: Mapping[str, str]) -> datetime | None:
    """Return when the limit resets, or None if GitHub didn't usably say."""
    timestamp = _int_header(headers, _RESET_HEADER)
    if timestamp is None:
        return None
    try:
        return datetime.fromtimestamp(timestamp, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def time_after(seconds: int) -> datetime | None:
    """Return the time *seconds* from now, or None if no calendar goes so far."""
    try:
        return datetime.now(UTC) + timedelta(seconds=seconds)
    except OverflowError:
        return None


def _int_header(headers: Mapping[str, str], name: str) -> int | None:
    try:
        return int(headers[name])
    except (KeyError, ValueError):
        return None
