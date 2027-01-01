"""What a client tells its app while it works, and what it has counted."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

__all__ = [
    "ClientEvent",
    "ClientStats",
    "RateLimitStatus",
    "RetryEvent",
    "WaitEvent",
]


@dataclass(frozen=True)
class RetryEvent:
    """A request failed in a way that may pass, and is about to be retried.

    Attributes:
        attempt: Which retry this is, from 1.
        wait_seconds: How long until it is sent.
        status_code: GitHub's answer, or None if the connection failed.
    """

    attempt: int
    wait_seconds: float
    status_code: int | None


@dataclass(frozen=True)
class WaitEvent:
    """GitHub asked the client to slow down, so its requests are waiting.

    Attributes:
        wait_seconds: How long GitHub asked for.
    """

    wait_seconds: int


#: Anything passed to an app's ``on_event``.
ClientEvent = RetryEvent | WaitEvent


@dataclass(frozen=True)
class RateLimitStatus:
    """One of GitHub's rate limits, as its latest response described it.

    Attributes:
        remaining: How many requests are left.
        reset_at: When the limit resets, in UTC, or None if GitHub didn't say.
    """

    remaining: int
    reset_at: datetime | None


@dataclass(frozen=True)
class ClientStats:
    """What a client has done so far.

    Attributes:
        rest_calls: REST requests sent, counting each retry.
        graphql_calls: GraphQL requests sent, counting each retry.
        limits: The latest state of each rate limit GitHub has mentioned, by
            GitHub's name for it, such as ``core``, ``search`` or ``graphql``.
    """

    rest_calls: int
    graphql_calls: int
    limits: Mapping[str, RateLimitStatus]
