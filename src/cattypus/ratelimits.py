"""Reading GitHub's rate limits from its responses."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

from .events import RateLimitStatus
from .graphql import error_type

__all__ = [
    "Refusal",
    "limit_resource",
    "limit_status",
    "refusal_in_errors",
    "refusal_in_response",
    "reset_time",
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
_RATE_LIMITED_TYPE = "RATE_LIMITED"


@dataclass(frozen=True)
class Refusal:
    """GitHub turned a request away for a rate limit, so it did nothing.

    Attributes:
        message: GitHub's explanation, if it gave one.
        wait_seconds: How long GitHub asked to wait for a secondary limit, or
            None if a primary limit is used up and no short wait can help.
    """

    message: str | None
    wait_seconds: int | None


def refusal_in_response(
    status: int, headers: Mapping[str, str], message: str | None
) -> Refusal | None:
    """Return the rate limit behind an error response, or None if it isn't one."""
    if status not in _REFUSALS:
        return None
    if _is_spent(headers):
        return Refusal(message, wait_seconds=None)
    text = (message or "").lower()
    if (
        _RETRY_AFTER_HEADER in headers
        or status == HTTPStatus.TOO_MANY_REQUESTS
        or _SECONDARY_MESSAGE in text
    ):
        return Refusal(message, wait_seconds=_wait_asked_for(headers))
    if _PRIMARY_MESSAGE in text:
        return Refusal(message, wait_seconds=None)
    return None


def refusal_in_errors(
    headers: Mapping[str, str], errors: Sequence[Any]
) -> Refusal | None:
    """Return the rate limit in a GraphQL reply's errors, or None.

    GraphQL reports one in a successful response, perhaps beside other errors.
    """
    for error in errors:
        message = str(error.get("message") or "") if isinstance(error, dict) else ""
        text = message.lower()
        if _SECONDARY_MESSAGE in text and not _is_spent(headers):
            return Refusal(message, wait_seconds=_wait_asked_for(headers))
        if (
            error_type(error) == _RATE_LIMITED_TYPE
            or _PRIMARY_MESSAGE in text
            or _SECONDARY_MESSAGE in text
        ):
            return Refusal(message or None, wait_seconds=None)
    return None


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


def _is_spent(headers: Mapping[str, str]) -> bool:
    return _int_header(headers, _REMAINING_HEADER) == 0


def _wait_asked_for(headers: Mapping[str, str]) -> int:
    asked = _int_header(headers, _RETRY_AFTER_HEADER)
    if asked is None:
        return _UNSPECIFIED_WAIT_SECONDS
    return max(asked, _MIN_WAIT_SECONDS)


def _int_header(headers: Mapping[str, str], name: str) -> int | None:
    try:
        return int(headers[name])
    except (KeyError, ValueError):
        return None
